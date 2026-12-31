#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct ArrowArrayStream {
  int (*get_schema)(struct ArrowArrayStream *, void *out);
  int (*get_next)(struct ArrowArrayStream *, void *out);
  const char *(*get_last_error)(struct ArrowArrayStream *);
  void (*release)(struct ArrowArrayStream *);
  void *private_data;
};

struct ResultStreamState {
  uint64_t handle;
  uint64_t release_schema;
  uint64_t release_array;
  uint64_t (*schema)(uint64_t, uint64_t, uint64_t, uint64_t, uint8_t *, size_t);
  uint64_t (*next)(uint64_t, uint64_t, uint64_t, uint64_t, bool *, uint8_t *, size_t);
  void (*close)(uint64_t);
  int32_t (*thread_enter)(void);
  int32_t (*trap_code)(void);
  const char *(*trap_message)(void);
  char error[1024];
};

// Arrow readers call from threads that Blood did not start.
static void enter_thread(const struct ResultStreamState *s) {
  static _Thread_local bool entered = false;
  if (!entered) entered = s->thread_enter() == 0;
}

// A trapped call returns 0, like one that worked, so its trap is checked first.
static int finish(struct ResultStreamState *s, uint64_t failed) {
  if (s->trap_code() != 0) {
    const char *message = s->trap_message();
    strncpy(s->error, message ? message : "the engine stopped", sizeof s->error - 1);
    return EIO;
  }
  if (failed) return EIO;
  s->error[0] = 0;
  return 0;
}

static int stream_schema(struct ArrowArrayStream *stream, void *out) {
  struct ResultStreamState *s = stream->private_data;
  enter_thread(s);
  memset(s->error, 0, sizeof s->error);
  uint64_t failed = s->schema(s->handle, (uint64_t)(uintptr_t)out, s->release_schema, s->release_array,
                              (uint8_t *)s->error, sizeof s->error - 1);
  return finish(s, failed);
}

static int stream_next(struct ArrowArrayStream *stream, void *out) {
  struct ResultStreamState *s = stream->private_data;
  enter_thread(s);
  memset(s->error, 0, sizeof s->error);
  bool more = false;
  uint64_t failed = s->next(s->handle, (uint64_t)(uintptr_t)out, s->release_schema, s->release_array, &more,
                            (uint8_t *)s->error, sizeof s->error - 1);
  int code = finish(s, failed);
  // An ArrowArray of 80 zero bytes counts as released, which marks the end.
  if (code == 0 && !more) memset(out, 0, 80);
  return code;
}

static const char *stream_last_error(struct ArrowArrayStream *stream) {
  struct ResultStreamState *s = stream->private_data;
  return s->error[0] ? s->error : NULL;
}

static void stream_release(struct ArrowArrayStream *stream) {
  struct ResultStreamState *s = stream->private_data;
  enter_thread(s);
  s->close(s->handle);
  free(s);
  stream->private_data = NULL;
  stream->release = NULL;
}

// Fills the ArrowArrayStream at `out` with the result `handle`. Returns 0 if that worked.
// The exports are looked up at run time: a library that only contains this package as a dependency
// does not have them, and must still link.
int32_t plasma_capi_stream(uint64_t handle, uint64_t out) {
  Dl_info info;
  if (!dladdr((void *)&plasma_capi_stream, &info) || !info.dli_fname) return 1;
  void *self = dlopen(info.dli_fname, RTLD_NOW | RTLD_LOCAL);
  if (!self) return 1;
  struct ResultStreamState *s = calloc(1, sizeof *s);
  if (!s) return 1;
  s->handle = handle;
  *(void **)&s->schema = dlsym(self, "plasma_result_schema");
  *(void **)&s->next = dlsym(self, "plasma_result_next");
  *(void **)&s->close = dlsym(self, "plasma_result_close");
  *(void **)&s->thread_enter = dlsym(self, "blood_thread_enter");
  *(void **)&s->trap_code = dlsym(self, "blood_last_trap_code");
  *(void **)&s->trap_message = dlsym(self, "blood_last_trap_msg");
  s->release_schema = (uint64_t)(uintptr_t)dlsym(self, "plasma_arrow_release_schema");
  s->release_array = (uint64_t)(uintptr_t)dlsym(self, "plasma_arrow_release_array");
  if (!s->schema || !s->next || !s->close || !s->thread_enter || !s->trap_code || !s->trap_message ||
      !s->release_schema || !s->release_array) {
    free(s);
    return 1;
  }
  struct ArrowArrayStream *stream = (struct ArrowArrayStream *)(uintptr_t)out;
  stream->get_schema = stream_schema;
  stream->get_next = stream_next;
  stream->get_last_error = stream_last_error;
  stream->release = stream_release;
  stream->private_data = s;
  return 0;
}
