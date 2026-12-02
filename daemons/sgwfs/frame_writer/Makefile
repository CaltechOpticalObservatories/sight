# GPU frame stream and its check. Needs CUDA and a libImageStreamIO built with USE_CUDA=ON.
MILK_CUDA ?= /usr/local/milk-cuda
CUDA_DIR ?= /usr/local/cuda
ISIO_INCLUDE ?= $(MILK_CUDA)/include/ImageStreamIO
ISIO_LIB ?= $(MILK_CUDA)/lib
CUDA_LIB ?= $(CUDA_DIR)/lib64

CFLAGS ?= -O2
CFLAGS += -std=gnu17 -Wall -Wextra -DHAVE_CUDA -I$(ISIO_INCLUDE) -I$(CUDA_DIR)/include
LDFLAGS += -L$(ISIO_LIB) -Wl,-rpath,$(ISIO_LIB) -L$(CUDA_LIB) -Wl,-rpath,$(CUDA_LIB)
LDLIBS = -lImageStreamIO -lcudart

gpu_stream_check: gpu_stream_check.o gpu_stream.o

gpu_stream.o gpu_stream_check.o: gpu_stream.h

clean:
	rm -f *.o gpu_stream_check

.PHONY: clean
