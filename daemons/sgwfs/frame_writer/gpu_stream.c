/*
 * GPU frame stream, see gpu_stream.h.
 */
#include "gpu_stream.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <cuda_runtime_api.h>

enum { NAXIS = 2, SEMAPHORES = 10, SHARED = 1, NO_CIRCULAR_BUFFER = 0 };

static int process_running(pid_t pid)
{
    // EPERM means the process exists but belongs to another user
    return pid > 0 && (kill(pid, 0) == 0 || errno == EPERM);
}

// A GPU stream cannot be created over an existing file. Read the old file's metadata directly:
// opening it as a stream would try to map its creator's GPU buffer.
static int remove_stale_file(gpu_stream *stream, const char *name)
{
    char path[1024];
    ImageStreamIO_filename(path, sizeof(path), name);
    const int file = open(path, O_RDONLY);
    if (file < 0) {
        return 0;
    }
    IMAGE_METADATA old = {0};
    const ssize_t read_bytes = pread(file, &old, sizeof(old), 0);
    close(file);
    if (read_bytes == (ssize_t)sizeof(old) && process_running(old.creatorPID)) {
        snprintf(stream->error, sizeof(stream->error), "%s belongs to running process %d",
                 name, (int)old.creatorPID);
        return -1;
    }
    if (unlink(path) != 0) {
        snprintf(stream->error, sizeof(stream->error), "cannot remove stale %s: %s", name,
                 strerror(errno));
        return -1;
    }
    return 0;
}

int gpu_stream_create(gpu_stream *stream, const char *name, uint32_t width, uint32_t height,
                      int device, int keyword_count)
{
    *stream = (gpu_stream){0};
    // Spin while waiting for a copy: the lowest latency, at the cost of a busy core
    if (cudaSetDevice(device) != cudaSuccess ||
        cudaSetDeviceFlags(cudaDeviceScheduleSpin) != cudaSuccess) {
        snprintf(stream->error, sizeof(stream->error), "cannot use GPU %d", device);
        return -1;
    }
    if (remove_stale_file(stream, name) != 0) {
        return -1;
    }
    uint32_t size[NAXIS] = {width, height};
    const errno_t created = ImageStreamIO_createIm_gpu(
        &stream->image, name, NAXIS, size, _DATATYPE_UINT16, (int8_t)device, SHARED,
        SEMAPHORES, keyword_count, MATH_DATA, NO_CIRCULAR_BUFFER);
    // A library built without CUDA reports success but allocates no GPU buffer
    if (created != IMAGESTREAMIO_SUCCESS || stream->image.array.raw == NULL) {
        gpu_stream_destroy(stream);
        snprintf(stream->error, sizeof(stream->error),
                 "cannot create %s on GPU %d (is libImageStreamIO built with CUDA?)", name,
                 device);
        return -1;
    }
    stream->frame_bytes = (size_t)width * height * sizeof(uint16_t);
    return 0;
}

int gpu_stream_post(gpu_stream *stream, const uint16_t *frame, const struct timespec *acquired)
{
    IMAGE *image = &stream->image;
    image->md->write = 1;
    const cudaError_t copied = cudaMemcpy(image->array.raw, frame, stream->frame_bytes,
                                          cudaMemcpyHostToDevice);
    if (copied != cudaSuccess) {
        image->md->write = 0;
        snprintf(stream->error, sizeof(stream->error), "cannot copy the frame to the GPU: %s",
                 cudaGetErrorString(copied));
        return -1;
    }
    // ImageStreamIO takes the time through a non-const pointer, so hand it a copy
    struct timespec stamp = acquired != NULL ? *acquired : (struct timespec){0};
    ImageStreamIO_UpdateIm_atime(image, acquired != NULL ? &stamp : NULL);
    return 0;
}

void gpu_stream_destroy(gpu_stream *stream)
{
    // destroyIm removes the file but leaves the GPU buffer allocated
    void *buffer = stream->image.array.raw;
    ImageStreamIO_destroyIm(&stream->image);
    cudaFree(buffer);
}
