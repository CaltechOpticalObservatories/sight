/*
 * Check a GPU frame stream end to end: a writer posts FRAMES 128x128 frames every PERIOD_US
 * microseconds while a reader process copies each one back from the GPU and checks every
 * pixel. Latency is from the start of the writer's copy to the reader waking up.
 *
 * usage: gpu_stream_check NAME FRAMES PERIOD_US
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cuda_runtime_api.h>

#include "gpu_stream.h"

enum { SIDE = 128, PIXELS = SIDE * SIDE, KEYWORDS = 16, GPU = 0, WAIT_S = 1 };

static const long NS_PER_S = 1000000000L;
static const double NS_PER_US = 1000.0;

static double microseconds_between(struct timespec start, struct timespec end)
{
    return ((double)(end.tv_sec - start.tv_sec) * NS_PER_S + (double)(end.tv_nsec - start.tv_nsec))
           / NS_PER_US;
}

static uint16_t pixel_value(uint64_t frame, int pixel)
{
    return (uint16_t)(frame + (uint64_t)pixel);
}

static int signal_other(int pipe_end) { return write(pipe_end, "x", 1) == 1; }

static int wait_for_other(int pipe_end)
{
    char byte = 0;
    return read(pipe_end, &byte, 1) == 1;
}

static int write_frames(const char *name, long frames, long period_us, int to_reader,
                        int from_reader)
{
    gpu_stream stream;
    if (gpu_stream_create(&stream, name, SIDE, SIDE, GPU, KEYWORDS) != 0) {
        fprintf(stderr, "writer: %s\n", stream.error);
        return -1;
    }
    uint16_t *frame = malloc(stream.frame_bytes);
    cudaHostRegister(frame, stream.frame_bytes, cudaHostRegisterDefault);
    signal_other(to_reader);
    wait_for_other(from_reader);

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    int result = 0;
    for (long index = 0; index < frames && result == 0; ++index) {
        for (int pixel = 0; pixel < PIXELS; ++pixel) {
            frame[pixel] = pixel_value((uint64_t)index, pixel);
        }
        struct timespec copy_start;
        clock_gettime(CLOCK_ISIO, &copy_start);
        result = gpu_stream_post(&stream, frame, &copy_start);
        next.tv_nsec += period_us * 1000;
        next.tv_sec += next.tv_nsec / NS_PER_S;
        next.tv_nsec %= NS_PER_S;
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
    }
    if (result != 0) {
        fprintf(stderr, "writer: %s\n", stream.error);
    }
    wait_for_other(from_reader);  // keep the GPU buffer until the reader is done with it
    gpu_stream_destroy(&stream);
    cudaHostUnregister(frame);
    free(frame);
    return result;
}

static int read_frames(const char *name, long frames, int from_writer, int to_writer)
{
    wait_for_other(from_writer);
    IMAGE image;
    if (ImageStreamIO_openIm(&image, name) != IMAGESTREAMIO_SUCCESS || image.array.raw == NULL) {
        fprintf(stderr, "reader: cannot open %s\n", name);
        signal_other(to_writer);
        return -1;
    }
    const int semaphore = ImageStreamIO_getsemwaitindex(&image, 0);
    ImageStreamIO_semflush(&image, semaphore);
    signal_other(to_writer);

    uint16_t frame[PIXELS];
    long seen = 0, checked = 0, wrong = 0;
    int timed_out = 0;
    double worst_us = 0.0, total_us = 0.0;
    uint64_t count = 0;
    while (count < (uint64_t)frames) {
        struct timespec deadline;
        clock_gettime(CLOCK_REALTIME, &deadline);
        deadline.tv_sec += WAIT_S;
        if (ImageStreamIO_semtimedwait(&image, semaphore, &deadline) != 0) {
            fprintf(stderr, "reader: no frame for %d s\n", WAIT_S);
            timed_out = 1;
            break;
        }
        struct timespec awake;
        clock_gettime(CLOCK_ISIO, &awake);
        if (image.md->cnt0 == count) {
            continue;
        }
        count = image.md->cnt0;
        const double latency_us = microseconds_between(image.md->atime, awake);
        total_us += latency_us;
        worst_us = latency_us > worst_us ? latency_us : worst_us;
        ++seen;
        cudaMemcpy(frame, image.array.raw, sizeof(frame), cudaMemcpyDeviceToHost);
        // The writer does not wait for readers: skip a frame replaced while it was copied
        if (image.md->cnt0 != count) {
            continue;
        }
        ++checked;
        for (int pixel = 0; pixel < PIXELS; ++pixel) {
            if (frame[pixel] != pixel_value(count - 1, pixel)) {
                ++wrong;
                break;
            }
        }
    }
    printf("%ld of %ld frames seen, %ld checked, %ld wrong\n", seen, frames, checked, wrong);
    if (seen > 0) {
        printf("copy start to reader awake: mean %.1f us, worst %.1f us\n", total_us / seen,
               worst_us);
    }
    cudaIpcCloseMemHandle(image.array.raw);
    ImageStreamIO_closeIm(&image);
    signal_other(to_writer);
    return !timed_out && checked > 0 && wrong == 0 ? 0 : -1;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s NAME FRAMES PERIOD_US\n", argv[0]);
        return EXIT_FAILURE;
    }
    const long frames = atol(argv[2]);
    const long period_us = atol(argv[3]);
    int to_reader[2], to_writer[2];
    if (pipe(to_reader) != 0 || pipe(to_writer) != 0) {
        perror("pipe");
        return EXIT_FAILURE;
    }
    // Fork before any CUDA call: a CUDA context does not survive fork, and a process cannot
    // map its own GPU buffer through IPC, so the reader is a separate process
    const pid_t reader = fork();
    if (reader == 0) {
        close(to_reader[1]);
        close(to_writer[0]);
        return read_frames(argv[1], frames, to_reader[0], to_writer[1]) == 0 ? EXIT_SUCCESS
                                                                                : EXIT_FAILURE;
    }
    close(to_reader[0]);
    close(to_writer[1]);
    const int written = write_frames(argv[1], frames, period_us, to_reader[1], to_writer[0]);
    if (written != 0) {
        close(to_reader[1]);  // wake the reader, which then finds no stream
    }
    int reader_status = 0;
    waitpid(reader, &reader_status, 0);
    const int passed = written == 0 && WIFEXITED(reader_status) && WEXITSTATUS(reader_status) == 0;
    printf("%s\n", passed ? "PASS" : "FAIL");
    return passed ? EXIT_SUCCESS : EXIT_FAILURE;
}
