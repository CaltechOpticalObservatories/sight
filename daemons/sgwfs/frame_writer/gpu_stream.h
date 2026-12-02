/*
 * GPU frame stream: an ImageStreamIO stream whose frames live on a GPU.
 *
 * Used by the C frame writer only: CUDA needs the system libstdc++, which breaks libnuvu, so
 * the Nuvu daemon never handles GPU frames. The GPU buffer is freed when the process that
 * created the stream exits, so the writer keeps one stream for its whole life.
 *
 * For the fastest copies, page-lock the host frame buffers once with cudaHostRegister.
 * Link against a libImageStreamIO built with USE_CUDA=ON.
 */
#ifndef SIGHT_GPU_STREAM_H
#define SIGHT_GPU_STREAM_H

#include <stddef.h>
#include <stdint.h>
#include <time.h>

#include "ImageStreamIO.h"

typedef struct {
    IMAGE image;
    size_t frame_bytes;
    char error[256];
} gpu_stream;

/// Create a 2-D uint16 stream of WIDTH x HEIGHT on GPU DEVICE. Replace a file left by a
/// process that has exited; refuse one whose creator still runs. Return 0, or -1 with the
/// reason in stream->error.
int gpu_stream_create(gpu_stream *stream, const char *name, uint32_t width, uint32_t height,
                      int device, int keyword_count);

/// Copy FRAME to the GPU, then publish it stamped with ACQUIRED (the write time if NULL).
/// Return 0, or -1 with the reason in stream->error.
int gpu_stream_post(gpu_stream *stream, const uint16_t *frame, const struct timespec *acquired);

/// Remove the stream and free its GPU buffer.
void gpu_stream_destroy(gpu_stream *stream);

#endif
