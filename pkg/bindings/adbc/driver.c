// The ADBC driver for Plasma. The driver manager loads this library and calls AdbcDriverInit (exported by
// lib.blood, which forwards here); every callback runs queries through this driver's plasma_adbc_* entry
// points, which wrap the libplasma engine linked into this same library, and hands the result out as an
// Arrow C Stream.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "adbc.h"

extern uint64_t plasma_adbc_open(const uint8_t *query_ptr, size_t query_len, uint64_t session, uint64_t *handle, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_session_open(const uint8_t *request_ptr, size_t request_len, uint64_t *handle, uint8_t *error_ptr, size_t error_len);
extern void plasma_adbc_session_close(uint64_t handle);
extern uint64_t plasma_adbc_meta_objects(const uint8_t *request_ptr, size_t request_len, uint64_t out_schema, uint64_t out_array, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_meta_table_types(uint64_t out_schema, uint64_t out_array, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_meta_table_schema(const uint8_t *request_ptr, size_t request_len, uint64_t out_schema, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_result_schema(uint64_t handle, uint64_t out_schema, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_result_next(uint64_t handle, uint64_t out_array, uint64_t release_schema, uint64_t release_array, bool *more, uint8_t *error_ptr, size_t error_len);
extern void plasma_adbc_result_close(uint64_t handle);
extern void plasma_adbc_release_schema(uint64_t schema);
extern void plasma_adbc_release_array(uint64_t array);
extern uint64_t plasma_adbc_params_open(uint64_t schema, uint64_t array, uint64_t *handle, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_params_stream_open(uint64_t schema, uint64_t *handle, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_params_push(uint64_t handle, uint64_t schema, uint64_t array, uint8_t *error_ptr, size_t error_len);
extern void plasma_adbc_params_close(uint64_t handle);
extern uint64_t plasma_adbc_session_query(const uint8_t *request_ptr, size_t request_len, uint64_t out_schema, uint64_t out_array, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_session_exec(const uint8_t *request_ptr, size_t request_len, uint64_t *rows, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_session_ingest(const uint8_t *request_ptr, size_t request_len, uint64_t *rows, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_params_schema(const uint8_t *request_ptr, size_t request_len, uint64_t out_schema, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);

typedef int32_t (*plasma_adbc_rt_int_fn)(void);
typedef const char *(*plasma_adbc_rt_msg_fn)(void);

AdbcStatusCode plasma_adbc_driver_init(int version, void *driver, struct AdbcError *error);

// The blood_* runtime symbols of this library, resolved through its own handle (dladdr on a local
// function), so the driver works whatever else the host has loaded. Test binaries link this file but
// never call it.
static void *plasma_adbc_self(void) {
  static void *handle;
  if (!handle) {
    Dl_info info;
    if (dladdr((void *)&plasma_adbc_driver_init, &info) && info.dli_fname) {
      handle = dlopen(info.dli_fname, RTLD_NOW | RTLD_LOCAL);
    }
    if (!handle) handle = dlopen(NULL, RTLD_NOW);
  }
  return handle;
}

static int32_t plasma_adbc_rt_int(const char *name) {
  plasma_adbc_rt_int_fn fn = (plasma_adbc_rt_int_fn)dlsym(plasma_adbc_self(), name);
  return fn ? fn() : 0;
}

static const char *plasma_adbc_rt_msg(const char *name) {
  plasma_adbc_rt_msg_fn fn = (plasma_adbc_rt_msg_fn)dlsym(plasma_adbc_self(), name);
  return fn ? fn() : NULL;
}

#define PLASMA_ADBC_ERROR_MAX 1024

struct PlasmaAdbcDatabase {
  char *uri;
};

struct PlasmaAdbcConnection {
  struct PlasmaAdbcDatabase *database;
  // The session of the database's `uri` directory: its tables answer the metadata calls and its
  // file tables are added to every query's request.
  uint64_t session;
};

struct PlasmaAdbcStatement {
  struct PlasmaAdbcConnection *connection;
  char *query;
  uint64_t result;
  // The bound parameters: one batch (`bind`) or the batches of a stream (`stream`), at most one.
  uint64_t bind;
  uint64_t stream;
  // The bulk-ingest options: the target table, and the mode ("create" when unset).
  char *ingest_table;
  char *ingest_db_schema;
  char *ingest_mode;
};

// An ArrowArrayStream over one open plasma result: the callbacks below move its schema and batches out
// through the Arrow C Data Interface.
struct PlasmaAdbcStream {
  struct PlasmaAdbcStatement *statement;
  uint64_t handle;
  int failed;
  char error[PLASMA_ADBC_ERROR_MAX];
};

// ADBC calls arrive on threads Blood did not start; each registers once so its Blood memory is freed when
// the thread exits.
static void plasma_adbc_thread(void) {
  static _Thread_local int entered = 0;
  if (!entered) {
    plasma_adbc_rt_int("blood_thread_enter");
    entered = 1;
  }
}

static char *plasma_adbc_dup(const char *s) {
  size_t n = strlen(s);
  char *copy = malloc(n + 1);
  if (copy) memcpy(copy, s, n + 1);
  return copy;
}

// A growable string for the JSON requests the metadata calls send to the engine.
struct plasma_adbc_sbuf {
  char *data;
  size_t len, cap;
};

static int plasma_adbc_sb_grow(struct plasma_adbc_sbuf *b, size_t extra) {
  if (b->len + extra + 1 <= b->cap) return 0;
  size_t cap = b->cap ? b->cap : 64;
  while (cap < b->len + extra + 1) cap *= 2;
  char *p = realloc(b->data, cap);
  if (!p) return -1;
  b->data = p;
  b->cap = cap;
  return 0;
}

static int plasma_adbc_sb_puts(struct plasma_adbc_sbuf *b, const char *s) {
  size_t n = strlen(s);
  if (plasma_adbc_sb_grow(b, n) != 0) return -1;
  memcpy(b->data + b->len, s, n);
  b->len += n;
  b->data[b->len] = 0;
  return 0;
}

static int plasma_adbc_sb_printf(struct plasma_adbc_sbuf *b, const char *fmt, ...) {
  char tmp[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(tmp, sizeof tmp, fmt, ap);
  va_end(ap);
  return plasma_adbc_sb_puts(b, tmp);
}

static int plasma_adbc_sb_json_str(struct plasma_adbc_sbuf *b, const char *s) {
  if (plasma_adbc_sb_puts(b, "\"") != 0) return -1;
  for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
    char tmp[8];
    switch (*p) {
      case '"': if (plasma_adbc_sb_puts(b, "\\\"")) return -1; break;
      case '\\': if (plasma_adbc_sb_puts(b, "\\\\")) return -1; break;
      case '\n': if (plasma_adbc_sb_puts(b, "\\n")) return -1; break;
      case '\r': if (plasma_adbc_sb_puts(b, "\\r")) return -1; break;
      case '\t': if (plasma_adbc_sb_puts(b, "\\t")) return -1; break;
      default:
        if (*p < 0x20) {
          snprintf(tmp, sizeof tmp, "\\u%04x", *p);
          if (plasma_adbc_sb_puts(b, tmp) != 0) return -1;
        } else {
          if (plasma_adbc_sb_grow(b, 1) != 0) return -1;
          b->data[b->len++] = (char)*p;
          b->data[b->len] = 0;
        }
    }
  }
  return plasma_adbc_sb_puts(b, "\"");
}

static int plasma_adbc_sb_opt_json_str(struct plasma_adbc_sbuf *b, const char *s) {
  return s ? plasma_adbc_sb_json_str(b, s) : plasma_adbc_sb_puts(b, "null");
}

static void plasma_adbc_sb_free(struct plasma_adbc_sbuf *b) {
  free(b->data);
  b->data = NULL;
  b->len = b->cap = 0;
}

static void plasma_adbc_error_release(struct AdbcError *error) {
  if (error->message) {
    free(error->message);
    error->message = NULL;
  }
  error->release = NULL;
}

static AdbcStatusCode plasma_adbc_set_error(struct AdbcError *error, AdbcStatusCode code, const char *fmt, ...) {
  if (!error) return code;
  if (error->release) error->release(error);
  char buf[PLASMA_ADBC_ERROR_MAX];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof buf, fmt, ap);
  va_end(ap);
  error->message = plasma_adbc_dup(buf);
  error->vendor_code = 0;
  memset(error->sqlstate, 0, sizeof error->sqlstate);
  error->release = plasma_adbc_error_release;
  return code;
}

// A plasma call that failed: rc is its return value, err its message buffer, and a Blood trap may have
// happened instead of a clean error return. Engine wordings map to ADBC statuses: "not found:" to NOT_FOUND
// (a missing table) and "already exists" to ALREADY_EXISTS (a create over an existing table).
static AdbcStatusCode plasma_adbc_query_error(struct AdbcError *error, uint64_t rc, const char *err) {
  int32_t trap = plasma_adbc_rt_int("blood_last_trap_code");
  if (trap != 0) {
    const char *msg = plasma_adbc_rt_msg("blood_last_trap_msg");
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "plasma stopped: %s", msg ? msg : "unknown trap");
  }
  AdbcStatusCode code = ADBC_STATUS_INTERNAL;
  if (strncmp(err, "not found:", 10) == 0) {
    code = ADBC_STATUS_NOT_FOUND;
  } else if (strstr(err, "already exists")) {
    code = ADBC_STATUS_ALREADY_EXISTS;
  }
  return plasma_adbc_set_error(error, code, "plasma: %s", err[0] ? err : "query failed (rc=%llu)", (unsigned long long)rc);
}


#ifndef ARROW_FLAG_NULLABLE
#define ARROW_FLAG_NULLABLE 2
#endif

// An ArrowArrayStream over one schema and one batch already exported by the engine: get_schema hands
// out the schema, the first get_next the batch, and every later one the end-of-stream marker.
struct PlasmaAdbcOneShot {
  struct ArrowSchema schema;
  struct ArrowArray array;
  int schema_moved, array_moved;
};

static int PlasmaAdbcOneShotGetSchema(struct ArrowArrayStream *stream, struct ArrowSchema *out) {
  plasma_adbc_thread();
  struct PlasmaAdbcOneShot *st = stream->private_data;
  memset(out, 0, sizeof *out);
  if (!st->schema_moved && st->schema.release) {
    *out = st->schema;
    memset(&st->schema, 0, sizeof st->schema);
    st->schema_moved = 1;
  }
  return 0;
}

static int PlasmaAdbcOneShotGetNext(struct ArrowArrayStream *stream, struct ArrowArray *out) {
  plasma_adbc_thread();
  struct PlasmaAdbcOneShot *st = stream->private_data;
  memset(out, 0, sizeof *out);
  if (!st->array_moved && st->array.release) {
    *out = st->array;
    memset(&st->array, 0, sizeof st->array);
    st->array_moved = 1;
  }
  return 0;
}

static const char *PlasmaAdbcOneShotGetLastError(struct ArrowArrayStream *stream) {
  (void)stream;
  return NULL;
}

static void PlasmaAdbcOneShotRelease(struct ArrowArrayStream *stream) {
  plasma_adbc_thread();
  struct PlasmaAdbcOneShot *st = stream->private_data;
  if (!st) return;
  if (st->schema.release) st->schema.release(&st->schema);
  if (st->array.release) st->array.release(&st->array);
  free(st);
  stream->private_data = NULL;
  stream->release = NULL;
}

static AdbcStatusCode plasma_adbc_oneshot_stream(struct ArrowArrayStream *out, struct ArrowSchema *schema, struct ArrowArray *array, struct AdbcError *error) {
  struct PlasmaAdbcOneShot *st = calloc(1, sizeof *st);
  if (!st) {
    if (schema->release) schema->release(schema);
    if (array->release) array->release(array);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  st->schema = *schema;
  memset(schema, 0, sizeof *schema);
  st->array = *array;
  memset(array, 0, sizeof *array);
  out->get_schema = PlasmaAdbcOneShotGetSchema;
  out->get_next = PlasmaAdbcOneShotGetNext;
  out->get_last_error = PlasmaAdbcOneShotGetLastError;
  out->release = PlasmaAdbcOneShotRelease;
  out->private_data = st;
  return ADBC_STATUS_OK;
}

// Minimal construction of Arrow C Data Interface structs for the static GetInfo result: the engine
// has no union arrays, so the driver builds the INFO_SCHEMA dense union itself.
static void plasma_adbc_arrow_schema_release(struct ArrowSchema *s) {
  if (!s) return;
  if (s->children) {
    for (int64_t i = 0; i < s->n_children; i++) {
      struct ArrowSchema *c = s->children[i];
      if (c) {
        if (c->release) c->release(c);
        free(c);
      }
    }
    free(s->children);
    s->children = NULL;
  }
  free((void *)s->format);
  free((void *)s->name);
  s->format = NULL;
  s->name = NULL;
  s->release = NULL;
}

static struct ArrowSchema *plasma_adbc_new_schema(const char *format, const char *name, int64_t flags, struct ArrowSchema **children, int64_t n_children) {
  struct ArrowSchema *s = calloc(1, sizeof *s);
  if (!s) return NULL;
  s->format = strdup(format);
  s->name = name ? strdup(name) : NULL;
  if (!s->format || (name && !s->name)) {
    plasma_adbc_arrow_schema_release(s);
    free(s);
    return NULL;
  }
  s->flags = flags;
  s->n_children = n_children;
  if (n_children > 0) {
    s->children = calloc((size_t)n_children, sizeof *s->children);
    if (!s->children) {
      plasma_adbc_arrow_schema_release(s);
      free(s);
      return NULL;
    }
    for (int64_t i = 0; i < n_children; i++) s->children[i] = children[i];
  }
  s->release = plasma_adbc_arrow_schema_release;
  return s;
}

static void plasma_adbc_arrow_array_release(struct ArrowArray *a) {
  if (!a) return;
  if (a->buffers) {
    for (int64_t i = 0; i < a->n_buffers; i++) free(a->buffers[i]);
    free(a->buffers);
    a->buffers = NULL;
  }
  if (a->children) {
    for (int64_t i = 0; i < a->n_children; i++) {
      struct ArrowArray *c = a->children[i];
      if (c) {
        if (c->release) c->release(c);
        free(c);
      }
    }
    free(a->children);
    a->children = NULL;
  }
  if (a->dictionary) {
    if (a->dictionary->release) a->dictionary->release(a->dictionary);
    free(a->dictionary);
    a->dictionary = NULL;
  }
  a->release = NULL;
}

static struct ArrowArray *plasma_adbc_new_array(int64_t length, int64_t n_buffers, int64_t n_children) {
  struct ArrowArray *a = calloc(1, sizeof *a);
  if (!a) return NULL;
  a->length = length;
  a->n_buffers = n_buffers;
  a->buffers = calloc((size_t)(n_buffers > 0 ? n_buffers : 1), sizeof *a->buffers);
  a->n_children = n_children;
  if (n_children > 0) a->children = calloc((size_t)n_children, sizeof *a->children);
  if (!a->buffers || (n_children > 0 && !a->children)) {
    plasma_adbc_arrow_array_release(a);
    free(a);
    return NULL;
  }
  a->release = plasma_adbc_arrow_array_release;
  return a;
}

static void *plasma_adbc_buf(const void *data, size_t len) {
  void *p = malloc(len ? len : 1);
  if (p && len) memcpy(p, data, len);
  return p;
}

// A primitive array of `n` values of `width` bytes; the validity buffer stays NULL because there are no nulls.
static struct ArrowArray *plasma_adbc_prim_array(const void *values, size_t width, int64_t n) {
  struct ArrowArray *a = plasma_adbc_new_array(n, 2, 0);
  if (!a) return NULL;
  a->buffers[1] = plasma_adbc_buf(values, width * (size_t)n);
  if (!a->buffers[1]) {
    plasma_adbc_arrow_array_release(a);
    free(a);
    return NULL;
  }
  return a;
}

static struct ArrowArray *plasma_adbc_utf8_array(const char *const *values, int64_t n) {
  int32_t *offs = malloc(((size_t)n + 1) * sizeof *offs);
  if (!offs) return NULL;
  size_t total = 0;
  offs[0] = 0;
  for (int64_t i = 0; i < n; i++) {
    total += strlen(values[i]);
    offs[i + 1] = (int32_t)total;
  }
  char *data = malloc(total ? total : 1);
  if (!data) {
    free(offs);
    return NULL;
  }
  size_t at = 0;
  for (int64_t i = 0; i < n; i++) {
    size_t l = strlen(values[i]);
    memcpy(data + at, values[i], l);
    at += l;
  }
  struct ArrowArray *a = plasma_adbc_new_array(n, 3, 0);
  if (!a) {
    free(offs);
    free(data);
    return NULL;
  }
  a->buffers[1] = offs;
  a->buffers[2] = data;
  return a;
}

// `bits` holds one byte per value; the Arrow bitmap is packed here.
static struct ArrowArray *plasma_adbc_bool_array(const uint8_t *bits, int64_t n) {
  size_t bytes = ((size_t)n + 7) / 8;
  uint8_t *packed = calloc(bytes ? bytes : 1, 1);
  if (!packed) return NULL;
  for (int64_t i = 0; i < n; i++)
    if (bits[i]) packed[i / 8] |= (uint8_t)(1u << (i % 8));
  struct ArrowArray *a = plasma_adbc_new_array(n, 2, 0);
  if (!a) {
    free(packed);
    return NULL;
  }
  a->buffers[1] = packed;
  return a;
}

static struct ArrowArray *plasma_adbc_empty_utf8(void) {
  int32_t zero = 0;
  struct ArrowArray *a = plasma_adbc_new_array(0, 3, 0);
  if (!a) return NULL;
  a->buffers[1] = plasma_adbc_buf(&zero, sizeof zero);
  a->buffers[2] = plasma_adbc_buf("", 1);
  return a;
}

static struct ArrowArray *plasma_adbc_empty_list(struct ArrowArray *values) {
  int32_t zero = 0;
  struct ArrowArray *a = plasma_adbc_new_array(0, 2, 1);
  if (!a) return NULL;
  a->buffers[1] = plasma_adbc_buf(&zero, sizeof zero);
  a->children[0] = values;
  return a;
}

#define PLASMA_ADBC_DRIVER_NAME "plasma"
#define PLASMA_ADBC_VERSION_TEXT "0.0.0"

enum {
  PLASMA_ADBC_INFO_STRING = 0,
  PLASMA_ADBC_INFO_BOOL = 1,
  PLASMA_ADBC_INFO_INT64 = 2,
  PLASMA_ADBC_INFO_INT32 = 3,
};

// The info codes this driver answers; ADBC_INFO_VENDOR_ARROW_VERSION and friends stay omitted.
static const struct {
  uint32_t code;
  int kind;
  const char *text;
  int64_t number;
} plasma_adbc_info_rows[] = {
    {ADBC_INFO_VENDOR_NAME, PLASMA_ADBC_INFO_STRING, "Plasma", 0},
    {ADBC_INFO_VENDOR_VERSION, PLASMA_ADBC_INFO_STRING, PLASMA_ADBC_VERSION_TEXT, 0},
    {ADBC_INFO_VENDOR_SQL, PLASMA_ADBC_INFO_BOOL, NULL, 1},
    {ADBC_INFO_VENDOR_SUBSTRAIT, PLASMA_ADBC_INFO_BOOL, NULL, 0},
    {ADBC_INFO_DRIVER_NAME, PLASMA_ADBC_INFO_STRING, PLASMA_ADBC_DRIVER_NAME, 0},
    {ADBC_INFO_DRIVER_VERSION, PLASMA_ADBC_INFO_STRING, PLASMA_ADBC_VERSION_TEXT, 0},
    {ADBC_INFO_DRIVER_ADBC_VERSION, PLASMA_ADBC_INFO_STRING, "1.1.0", 0},
};

// Builds the GetInfo result for the requested codes (all when NULL) into `out_schema`/`out_array`.
// Returns 0, or -1 when out of memory (the partial structs are released).
static int plasma_adbc_build_info(const uint32_t *info_codes, size_t info_codes_length, struct ArrowSchema *out_schema, struct ArrowArray *out_array) {
  const size_t total = sizeof plasma_adbc_info_rows / sizeof *plasma_adbc_info_rows;
  uint32_t *codes = malloc((total ? total : 1) * sizeof *codes);
  const char **strings = malloc((total ? total : 1) * sizeof *strings);
  uint8_t *bools = malloc(total ? total : 1);
  int64_t *i64s = malloc((total ? total : 1) * sizeof *i64s);
  int32_t *i32s = malloc((total ? total : 1) * sizeof *i32s);
  int64_t n = 0, n_strings = 0, n_bools = 0, n_i64 = 0, n_i32 = 0;
  if (!codes || !strings || !bools || !i64s || !i32s) goto oom;
  for (size_t i = 0; i < total; i++) {
    if (info_codes) {
      int wanted = 0;
      for (size_t j = 0; j < info_codes_length; j++)
        if (info_codes[j] == plasma_adbc_info_rows[i].code) {
          wanted = 1;
          break;
        }
      if (!wanted) continue;
    }
    codes[n] = plasma_adbc_info_rows[i].code;
    switch (plasma_adbc_info_rows[i].kind) {
      case PLASMA_ADBC_INFO_STRING: strings[n_strings++] = plasma_adbc_info_rows[i].text; break;
      case PLASMA_ADBC_INFO_BOOL: bools[n_bools++] = plasma_adbc_info_rows[i].number ? 1 : 0; break;
      case PLASMA_ADBC_INFO_INT64: i64s[n_i64++] = plasma_adbc_info_rows[i].number; break;
      default: i32s[n_i32++] = (int32_t)plasma_adbc_info_rows[i].number; break;
    }
    n++;
  }

  struct ArrowArray *string_child = plasma_adbc_utf8_array(strings, n_strings);
  struct ArrowArray *bool_child = plasma_adbc_bool_array(bools, n_bools);
  struct ArrowArray *i64_child = plasma_adbc_prim_array(i64s, sizeof(int64_t), n_i64);
  struct ArrowArray *i32_child = plasma_adbc_prim_array(i32s, sizeof(int32_t), n_i32);
  struct ArrowArray *empty_utf8 = plasma_adbc_empty_utf8();
  struct ArrowArray *string_list_child = plasma_adbc_empty_list(empty_utf8);
  struct ArrowArray *empty_i32 = plasma_adbc_prim_array(NULL, sizeof(int32_t), 0);
  struct ArrowArray *value_list_child = plasma_adbc_empty_list(empty_i32);
  struct ArrowArray *entries_child = plasma_adbc_new_array(0, 1, 2);
  struct ArrowArray *map_child = plasma_adbc_new_array(0, 2, 1);
  if (map_child) {
    int32_t zero = 0;
    map_child->buffers[1] = plasma_adbc_buf(&zero, sizeof zero);
    if (!map_child->buffers[1]) {
      plasma_adbc_arrow_array_release(map_child);
      free(map_child);
      map_child = NULL;
    }
  }
  if (!string_child || !bool_child || !i64_child || !i32_child || !string_list_child || !value_list_child || !entries_child || !map_child) goto oom;
  entries_child->children[0] = plasma_adbc_prim_array(NULL, sizeof(int32_t), 0);
  entries_child->children[1] = value_list_child;
  map_child->children[0] = entries_child;
  if (!entries_child->children[0]) goto oom;

  int8_t *type_ids = malloc((size_t)(n ? n : 1));
  int32_t *value_offsets = malloc(((size_t)n + 1) * sizeof *value_offsets);
  if (!type_ids || !value_offsets) goto oom;
  int64_t per_kind[4] = {0, 0, 0, 0};
  for (int64_t i = 0; i < n; i++) {
    int kind = -1;
    for (size_t r = 0; r < total; r++)
      if (plasma_adbc_info_rows[r].code == codes[i]) {
        kind = plasma_adbc_info_rows[r].kind;
        break;
      }
    type_ids[i] = (int8_t)kind;
    value_offsets[i] = (int32_t)per_kind[kind];
    per_kind[kind]++;
  }

  struct ArrowArray *uni = plasma_adbc_new_array(n, 2, 6);
  if (!uni) goto oom;
  uni->buffers[0] = type_ids;
  uni->buffers[1] = value_offsets;
  uni->children[0] = string_child;
  uni->children[1] = bool_child;
  uni->children[2] = i64_child;
  uni->children[3] = i32_child;
  uni->children[4] = string_list_child;
  uni->children[5] = map_child;
  struct ArrowArray *codes_array = plasma_adbc_prim_array(codes, sizeof(uint32_t), n);
  struct ArrowArray *batch = plasma_adbc_new_array(n, 1, 2);
  if (!codes_array || !batch) goto oom;
  batch->children[0] = codes_array;
  batch->children[1] = uni;

  struct ArrowSchema *u_children[6];
  u_children[0] = plasma_adbc_new_schema("u", "string_value", ARROW_FLAG_NULLABLE, NULL, 0);
  u_children[1] = plasma_adbc_new_schema("b", "bool_value", ARROW_FLAG_NULLABLE, NULL, 0);
  u_children[2] = plasma_adbc_new_schema("l", "int64_value", ARROW_FLAG_NULLABLE, NULL, 0);
  u_children[3] = plasma_adbc_new_schema("i", "int32_bitmask", ARROW_FLAG_NULLABLE, NULL, 0);
  struct ArrowSchema *item_utf8 = plasma_adbc_new_schema("u", "item", ARROW_FLAG_NULLABLE, NULL, 0);
  u_children[4] = plasma_adbc_new_schema("+l", "string_list", ARROW_FLAG_NULLABLE, &item_utf8, 1);
  struct ArrowSchema *key_schema = plasma_adbc_new_schema("i", "key", 0, NULL, 0);
  struct ArrowSchema *item_i32 = plasma_adbc_new_schema("i", "item", ARROW_FLAG_NULLABLE, NULL, 0);
  struct ArrowSchema *value_schema = plasma_adbc_new_schema("+l", "value", ARROW_FLAG_NULLABLE, &item_i32, 1);
  struct ArrowSchema *entries_schemas[2] = {key_schema, value_schema};
  struct ArrowSchema *entries_schema = plasma_adbc_new_schema("+s", "entries", 0, entries_schemas, 2);
  u_children[5] = plasma_adbc_new_schema("+m", "int32_to_int32_list_map", ARROW_FLAG_NULLABLE, &entries_schema, 1);
  struct ArrowSchema *info_value_schema = plasma_adbc_new_schema("+ud:0,1,2,3,4,5", "info_value", ARROW_FLAG_NULLABLE, u_children, 6);
  struct ArrowSchema *name_schema = plasma_adbc_new_schema("I", "info_name", 0, NULL, 0);
  if (!u_children[0] || !u_children[1] || !u_children[2] || !u_children[3] || !item_utf8 || !u_children[4] || !key_schema || !item_i32 || !value_schema || !entries_schema || !u_children[5] || !info_value_schema || !name_schema) goto oom;
  struct ArrowSchema *top_children[2] = {name_schema, info_value_schema};
  struct ArrowSchema *top_schema = plasma_adbc_new_schema("+s", NULL, 0, top_children, 2);
  if (!top_schema) goto oom;

  free(codes);
  free(strings);
  free(bools);
  free(i64s);
  free(i32s);
  *out_schema = *top_schema;
  free(top_schema);
  *out_array = *batch;
  free(batch);
  return 0;

oom:
  free(codes);
  free(strings);
  free(bools);
  free(i64s);
  free(i32s);
  return -1;
}

static AdbcStatusCode PlasmaAdbcDriverRelease(struct AdbcDriver *driver, struct AdbcError *error) {
  (void)error;
  if (driver) driver->private_data = NULL;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcDatabaseNew(struct AdbcDatabase *database, struct AdbcError *error) {
  plasma_adbc_thread();
  if (!database) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "database is NULL");
  struct PlasmaAdbcDatabase *state = calloc(1, sizeof *state);
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  database->private_data = state;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcDatabaseInit(struct AdbcDatabase *database, struct AdbcError *error) {
  if (!database) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "database is NULL");
  if (!database->private_data) return PlasmaAdbcDatabaseNew(database, error);
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcDatabaseSetOption(struct AdbcDatabase *database, const char *key, const char *value, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcDatabase *state = database->private_data;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "database is not initialized");
  if (!key || !value) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "option key and value must not be NULL");
  if (strcmp(key, ADBC_OPTION_URI) == 0) {
    char *copy = plasma_adbc_dup(value);
    if (!copy) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    free(state->uri);
    state->uri = copy;
    return ADBC_STATUS_OK;
  }
  if (strcmp(key, ADBC_OPTION_USERNAME) == 0 || strcmp(key, ADBC_OPTION_PASSWORD) == 0) {
    return ADBC_STATUS_OK;
  }
  return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "database option '%s' is not supported", key);
}

static AdbcStatusCode PlasmaAdbcDatabaseRelease(struct AdbcDatabase *database, struct AdbcError *error) {
  (void)error;
  if (!database) return ADBC_STATUS_OK;
  struct PlasmaAdbcDatabase *state = database->private_data;
  if (state) {
    free(state->uri);
    free(state);
    database->private_data = NULL;
  }
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcConnectionNew(struct AdbcConnection *connection, struct AdbcError *error) {
  plasma_adbc_thread();
  if (!connection) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "connection is NULL");
  struct PlasmaAdbcConnection *state = calloc(1, sizeof *state);
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  connection->private_data = state;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcConnectionInit(struct AdbcConnection *connection, struct AdbcDatabase *database, struct AdbcError *error) {
  if (!connection) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "connection is NULL");
  if (!database || !database->private_data)
    return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "database is not initialized; call AdbcDatabaseInit first");
  if (!connection->private_data) return PlasmaAdbcConnectionNew(connection, error);
  struct PlasmaAdbcConnection *state = connection->private_data;
  state->database = database->private_data;
  if (state->session) {
    plasma_adbc_session_close(state->session);
    state->session = 0;
  }
  // The database's `uri` is the session's data directory: its `.parquet` files are the tables the
  // metadata calls list and the queries read.
  const char *dir = state->database->uri ? state->database->uri : ".";
  struct plasma_adbc_sbuf req = {0};
  if (plasma_adbc_sb_puts(&req, "{\"dir\":") != 0 || plasma_adbc_sb_json_str(&req, dir) != 0 || plasma_adbc_sb_puts(&req, "}") != 0) {
    plasma_adbc_sb_free(&req);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_session_open((const uint8_t *)req.data, req.len, &state->session, err, sizeof err);
  plasma_adbc_sb_free(&req);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) {
    state->session = 0;
    return plasma_adbc_query_error(error, rc, (const char *)err);
  }
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcConnectionSetOption(struct AdbcConnection *connection, const char *key, const char *value, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcConnection *state = connection->private_data;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!key || !value) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "option key and value must not be NULL");
  if (strcmp(key, ADBC_CONNECTION_OPTION_AUTOCOMMIT) == 0 || strcmp(key, ADBC_CONNECTION_OPTION_READ_ONLY) == 0) {
    return ADBC_STATUS_OK;
  }
  return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "connection option '%s' is not supported", key);
}

static AdbcStatusCode PlasmaAdbcConnectionRelease(struct AdbcConnection *connection, struct AdbcError *error) {
  (void)error;
  if (!connection) return ADBC_STATUS_OK;
  struct PlasmaAdbcConnection *state = connection->private_data;
  if (state) {
    if (state->session) {
      plasma_adbc_session_close(state->session);
      state->session = 0;
    }
    free(state);
    connection->private_data = NULL;
  }
  return ADBC_STATUS_OK;
}

// Plasma runs queries read-only and every statement commits on its own.
static AdbcStatusCode PlasmaAdbcConnectionCommit(struct AdbcConnection *connection, struct AdbcError *error) {
  plasma_adbc_thread();
  if (!connection->private_data) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcConnectionRollback(struct AdbcConnection *connection, struct AdbcError *error) {
  return PlasmaAdbcConnectionCommit(connection, error);
}


static AdbcStatusCode PlasmaAdbcConnectionGetInfo(struct AdbcConnection *connection, const uint32_t *info_codes, size_t info_codes_length, struct ArrowArrayStream *out, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcConnection *state = connection ? connection->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!out) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "out is NULL");
  struct ArrowSchema schema;
  struct ArrowArray array;
  memset(&schema, 0, sizeof schema);
  memset(&array, 0, sizeof array);
  if (plasma_adbc_build_info(info_codes, info_codes_length, &schema, &array) != 0)
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory while building the info result");
  return plasma_adbc_oneshot_stream(out, &schema, &array, error);
}

static AdbcStatusCode PlasmaAdbcConnectionGetObjects(struct AdbcConnection *connection, int depth, const char *catalog, const char *db_schema, const char *table_name, const char **table_type, const char *column_name, struct ArrowArrayStream *out, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcConnection *state = connection ? connection->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!out) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "out is NULL");
  struct plasma_adbc_sbuf req = {0};
  int bad = plasma_adbc_sb_printf(&req, "{\"session\":%llu,\"depth\":%d", (unsigned long long)state->session, depth) != 0
            || plasma_adbc_sb_puts(&req, ",\"catalog\":") != 0 || plasma_adbc_sb_opt_json_str(&req, catalog) != 0
            || plasma_adbc_sb_puts(&req, ",\"db_schema\":") != 0 || plasma_adbc_sb_opt_json_str(&req, db_schema) != 0
            || plasma_adbc_sb_puts(&req, ",\"table_name\":") != 0 || plasma_adbc_sb_opt_json_str(&req, table_name) != 0
            || plasma_adbc_sb_puts(&req, ",\"table_types\":") != 0;
  if (!bad && table_type) {
    bad = plasma_adbc_sb_puts(&req, "[") != 0;
    for (const char **t = table_type; !bad && *t; t++) {
      if (t != table_type) bad = plasma_adbc_sb_puts(&req, ",") != 0;
      if (!bad) bad = plasma_adbc_sb_json_str(&req, *t) != 0;
    }
    if (!bad) bad = plasma_adbc_sb_puts(&req, "]") != 0;
  } else if (!bad) {
    bad = plasma_adbc_sb_puts(&req, "null") != 0;
  }
  if (!bad) bad = plasma_adbc_sb_puts(&req, ",\"column_name\":") != 0 || plasma_adbc_sb_opt_json_str(&req, column_name) != 0 || plasma_adbc_sb_puts(&req, "}") != 0;
  if (bad) {
    plasma_adbc_sb_free(&req);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  struct ArrowSchema schema;
  struct ArrowArray array;
  memset(&schema, 0, sizeof schema);
  memset(&array, 0, sizeof array);
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_meta_objects((const uint8_t *)req.data, req.len, (uint64_t)(uintptr_t)&schema, (uint64_t)(uintptr_t)&array,
                                          (uint64_t)(uintptr_t)&plasma_adbc_release_schema, (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
  plasma_adbc_sb_free(&req);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  return plasma_adbc_oneshot_stream(out, &schema, &array, error);
}

static AdbcStatusCode PlasmaAdbcConnectionGetTableSchema(struct AdbcConnection *connection, const char *catalog, const char *db_schema, const char *table_name, struct ArrowSchema *schema, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcConnection *state = connection ? connection->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!schema) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "schema is NULL");
  if (!table_name) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "table_name is NULL");
  struct plasma_adbc_sbuf req = {0};
  int bad = plasma_adbc_sb_printf(&req, "{\"session\":%llu", (unsigned long long)state->session) != 0
            || plasma_adbc_sb_puts(&req, ",\"catalog\":") != 0 || plasma_adbc_sb_opt_json_str(&req, catalog) != 0
            || plasma_adbc_sb_puts(&req, ",\"db_schema\":") != 0 || plasma_adbc_sb_opt_json_str(&req, db_schema) != 0
            || plasma_adbc_sb_puts(&req, ",\"table\":") != 0 || plasma_adbc_sb_json_str(&req, table_name) != 0
            || plasma_adbc_sb_puts(&req, "}") != 0;
  if (bad) {
    plasma_adbc_sb_free(&req);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  memset(schema, 0, sizeof *schema);
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_meta_table_schema((const uint8_t *)req.data, req.len, (uint64_t)(uintptr_t)schema,
                                              (uint64_t)(uintptr_t)&plasma_adbc_release_schema, (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
  plasma_adbc_sb_free(&req);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) {
    // The engine words a missing table as "not found: ...", which ADBC reports as NOT_FOUND.
    if (strncmp((const char *)err, "not found:", 10) == 0)
      return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "plasma: %s", (const char *)err);
    return plasma_adbc_query_error(error, rc, (const char *)err);
  }
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcConnectionGetTableTypes(struct AdbcConnection *connection, struct ArrowArrayStream *out, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcConnection *state = connection ? connection->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!out) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "out is NULL");
  struct ArrowSchema schema;
  struct ArrowArray array;
  memset(&schema, 0, sizeof schema);
  memset(&array, 0, sizeof array);
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_meta_table_types((uint64_t)(uintptr_t)&schema, (uint64_t)(uintptr_t)&array,
                                             (uint64_t)(uintptr_t)&plasma_adbc_release_schema, (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  return plasma_adbc_oneshot_stream(out, &schema, &array, error);
}

static AdbcStatusCode PlasmaAdbcStatementNew(struct AdbcConnection *connection, struct AdbcStatement *statement, struct AdbcError *error) {
  plasma_adbc_thread();
  if (!connection || !connection->private_data)
    return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "connection is not initialized");
  if (!statement) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "statement is NULL");
  struct PlasmaAdbcStatement *state = calloc(1, sizeof *state);
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  state->connection = connection->private_data;
  statement->private_data = state;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementSetSqlQuery(struct AdbcStatement *statement, const char *query, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement->private_data;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!query) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "query is NULL");
  char *copy = plasma_adbc_dup(query);
  if (!copy) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  free(state->query);
  state->query = copy;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementSetOption(struct AdbcStatement *statement, const char *key, const char *value, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement ? statement->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!key || !value) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "option key and value must not be NULL");
  // The bulk-ingest options: the target table and schema, the mode, and a temporary table (accepted, the
  // session's tables live in memory until the connection closes anyway).
  if (strcmp(key, ADBC_INGEST_OPTION_TARGET_TABLE) == 0) {
    char *copy = plasma_adbc_dup(value);
    if (!copy) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    free(state->ingest_table);
    state->ingest_table = copy;
    return ADBC_STATUS_OK;
  }
  if (strcmp(key, ADBC_INGEST_OPTION_TARGET_DB_SCHEMA) == 0) {
    char *copy = plasma_adbc_dup(value);
    if (!copy) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    free(state->ingest_db_schema);
    state->ingest_db_schema = copy;
    return ADBC_STATUS_OK;
  }
  if (strcmp(key, ADBC_INGEST_OPTION_TARGET_CATALOG) == 0) {
    // One catalog, "plasma"; anything else has no tables here.
    if (strcmp(value, "plasma") != 0)
      return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "catalog '%s' is not supported; the driver has one catalog, plasma", value);
    return ADBC_STATUS_OK;
  }
  if (strcmp(key, ADBC_INGEST_OPTION_MODE) == 0) {
    if (strcmp(value, ADBC_INGEST_OPTION_MODE_CREATE) != 0 && strcmp(value, ADBC_INGEST_OPTION_MODE_APPEND) != 0 &&
        strcmp(value, ADBC_INGEST_OPTION_MODE_REPLACE) != 0 && strcmp(value, ADBC_INGEST_OPTION_MODE_CREATE_APPEND) != 0) {
      return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "unknown ingest mode '%s'; use %s, %s, %s or %s", value,
                                   ADBC_INGEST_OPTION_MODE_CREATE, ADBC_INGEST_OPTION_MODE_APPEND,
                                   ADBC_INGEST_OPTION_MODE_REPLACE, ADBC_INGEST_OPTION_MODE_CREATE_APPEND);
    }
    char *copy = plasma_adbc_dup(value);
    if (!copy) return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    free(state->ingest_mode);
    state->ingest_mode = copy;
    return ADBC_STATUS_OK;
  }
  if (strcmp(key, ADBC_INGEST_OPTION_TEMPORARY) == 0) {
    return ADBC_STATUS_OK;
  }
  return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "statement option '%s' is not supported", key);
}

// Plasma plans a query when it starts running it, so preparing only checks that a query is set.
static AdbcStatusCode PlasmaAdbcStatementPrepare(struct AdbcStatement *statement, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement->private_data;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!state->query) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "no SQL query set; call AdbcStatementSetSqlQuery first");
  return ADBC_STATUS_OK;
}

static int plasma_adbc_stream_fail(struct PlasmaAdbcStream *stream, uint64_t rc, const char *err) {
  int32_t trap = plasma_adbc_rt_int("blood_last_trap_code");
  if (trap != 0) {
    const char *msg = plasma_adbc_rt_msg("blood_last_trap_msg");
    snprintf(stream->error, sizeof stream->error, "plasma stopped: %s", msg ? msg : "unknown trap");
  } else if (err[0]) {
    snprintf(stream->error, sizeof stream->error, "plasma: %s", err);
  } else {
    snprintf(stream->error, sizeof stream->error, "plasma: query failed (rc=%llu)", (unsigned long long)rc);
  }
  stream->failed = 1;
  return EIO;
}

static int PlasmaAdbcStreamGetSchema(struct ArrowArrayStream *stream, struct ArrowSchema *out) {
  plasma_adbc_thread();
  struct PlasmaAdbcStream *st = stream->private_data;
  memset(out, 0, sizeof *out);
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_result_schema(st->handle, (uint64_t)(uintptr_t)out,
                                     (uint64_t)(uintptr_t)&plasma_adbc_release_schema,
                                     (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_stream_fail(st, rc, (const char *)err);
  return 0;
}

static int PlasmaAdbcStreamGetNext(struct ArrowArrayStream *stream, struct ArrowArray *out) {
  plasma_adbc_thread();
  struct PlasmaAdbcStream *st = stream->private_data;
  memset(out, 0, sizeof *out);
  bool more = false;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_result_next(st->handle, (uint64_t)(uintptr_t)out,
                                   (uint64_t)(uintptr_t)&plasma_adbc_release_schema,
                                   (uint64_t)(uintptr_t)&plasma_adbc_release_array, &more, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_stream_fail(st, rc, (const char *)err);
  // After the last batch plasma wrote nothing, so out->release stays NULL: the end-of-stream marker.
  return 0;
}

static const char *PlasmaAdbcStreamGetLastError(struct ArrowArrayStream *stream) {
  struct PlasmaAdbcStream *st = stream->private_data;
  return st && st->failed ? st->error : NULL;
}

static void PlasmaAdbcStreamRelease(struct ArrowArrayStream *stream) {
  plasma_adbc_thread();
  struct PlasmaAdbcStream *st = stream->private_data;
  if (!st) return;
  if (st->handle) {
    if (st->statement && st->statement->result == st->handle) st->statement->result = 0;
    plasma_adbc_result_close(st->handle);
    st->handle = 0;
  }
  stream->private_data = NULL;
  stream->release = NULL;
  free(st);
}

// The `plasma_adbc_session_query`/`plasma_adbc_session_exec` request of a statement: its session, SQL text
// and bound parameter handles.
static int plasma_adbc_run_request(struct plasma_adbc_sbuf *req, uint64_t session, const char *sql, uint64_t bind, uint64_t stream) {
  return plasma_adbc_sb_printf(req, "{\"session\":%llu,\"sql\":", (unsigned long long)session) != 0
         || plasma_adbc_sb_json_str(req, sql) != 0
         || plasma_adbc_sb_printf(req, ",\"bind\":%llu,\"stream\":%llu}", (unsigned long long)bind, (unsigned long long)stream) != 0;
}

// The `plasma_adbc_session_ingest` request of a bulk ingest: the target table, mode and bound handles.
static int plasma_adbc_ingest_request(struct plasma_adbc_sbuf *req, uint64_t session, const struct PlasmaAdbcStatement *state) {
  const char *mode = "create";
  if (state->ingest_mode) {
    // The option value is "adbc.ingest.mode.<mode>"; the engine wants the short mode.
    const char *prefix = "adbc.ingest.mode.";
    if (strncmp(state->ingest_mode, prefix, strlen(prefix)) == 0) mode = state->ingest_mode + strlen(prefix);
  }
  int bad = plasma_adbc_sb_printf(req, "{\"session\":%llu,\"table\":", (unsigned long long)session) != 0
            || plasma_adbc_sb_json_str(req, state->ingest_table) != 0
            || plasma_adbc_sb_puts(req, ",\"db_schema\":") != 0 || plasma_adbc_sb_opt_json_str(req, state->ingest_db_schema) != 0
            || plasma_adbc_sb_puts(req, ",\"mode\":") != 0 || plasma_adbc_sb_json_str(req, mode) != 0
            || plasma_adbc_sb_printf(req, ",\"bind\":%llu,\"stream\":%llu}", (unsigned long long)state->bind, (unsigned long long)state->stream) != 0;
  return bad;
}

// Runs the bulk ingest of a statement that has a target table and no SQL query: the bound batch or stream
// becomes the table (mode "create"), or is appended to it. Writes the rows written into `rows_affected`.
static AdbcStatusCode plasma_adbc_statement_ingest(struct PlasmaAdbcStatement *stmt, struct ArrowArrayStream *out, int64_t *rows_affected, struct AdbcError *error) {
  struct plasma_adbc_sbuf req = {0};
  if (plasma_adbc_ingest_request(&req, stmt->connection ? stmt->connection->session : 0, stmt) != 0) {
    plasma_adbc_sb_free(&req);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  uint64_t rows = 0;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_session_ingest((const uint8_t *)req.data, req.len, &rows, err, sizeof err);
  plasma_adbc_sb_free(&req);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  if (rows_affected) *rows_affected = (int64_t)rows;
  if (out) {
    // The caller asked for a result set as well: serve an empty one (zero columns, zero rows).
    struct ArrowSchema *schema = plasma_adbc_new_schema("+s", NULL, 0, NULL, 0);
    struct ArrowArray *array = plasma_adbc_new_array(0, 1, 0);
    if (!schema || !array) {
      if (schema) { plasma_adbc_arrow_schema_release(schema); free(schema); }
      if (array) { plasma_adbc_arrow_array_release(array); free(array); }
      return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    }
    struct ArrowSchema s = *schema;
    struct ArrowArray a = *array;
    free(schema);
    free(array);
    return plasma_adbc_oneshot_stream(out, &s, &a, error);
  }
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementBind(struct AdbcStatement *statement, struct ArrowArray *values, struct ArrowSchema *schema, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement ? statement->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!values || !schema) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "values and schema must not be NULL");
  if (state->stream) {
    plasma_adbc_params_close(state->stream);
    state->stream = 0;
  }
  if (state->bind) {
    plasma_adbc_params_close(state->bind);
    state->bind = 0;
  }
  uint64_t handle = 0;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_params_open((uint64_t)(uintptr_t)schema, (uint64_t)(uintptr_t)values, &handle, err, sizeof err);
  // The driver takes ownership of the caller's structs (ADBC: it calls their release callbacks itself),
  // after the engine has copied the batch out of them.
  if (values->release) values->release(values);
  if (schema->release) schema->release(schema);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  state->bind = handle;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementBindStream(struct AdbcStatement *statement, struct ArrowArrayStream *stream, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement ? statement->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!stream) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "stream is NULL");
  if (state->bind) {
    plasma_adbc_params_close(state->bind);
    state->bind = 0;
  }
  if (state->stream) {
    plasma_adbc_params_close(state->stream);
    state->stream = 0;
  }
  if (!stream->get_schema || !stream->get_next) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "the stream has no get_schema/get_next callbacks");
  struct ArrowSchema schema;
  memset(&schema, 0, sizeof schema);
  int grc = stream->get_schema(stream, &schema);
  if (grc != 0) {
    const char *msg = stream->get_last_error ? stream->get_last_error(stream) : NULL;
    if (stream->release) stream->release(stream);
    return plasma_adbc_set_error(error, ADBC_STATUS_IO, "cannot read the bound stream's schema: %s", msg ? msg : "get_schema failed");
  }
  uint64_t handle = 0;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_params_stream_open((uint64_t)(uintptr_t)&schema, &handle, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) {
    if (schema.release) schema.release(&schema);
    if (stream->release) stream->release(stream);
    return plasma_adbc_query_error(error, rc, (const char *)err);
  }
  // Read the whole stream now, one batch at a time, into the handle; the caller may release the stream as
  // soon as BindStream returns.
  AdbcStatusCode status = ADBC_STATUS_OK;
  for (;;) {
    struct ArrowArray array;
    memset(&array, 0, sizeof array);
    grc = stream->get_next(stream, &array);
    if (grc != 0) {
      const char *msg = stream->get_last_error ? stream->get_last_error(stream) : NULL;
      status = plasma_adbc_set_error(error, ADBC_STATUS_IO, "cannot read the bound stream: %s", msg ? msg : "get_next failed");
      break;
    }
    if (!array.release) break;  // end of stream
    uint8_t perr[PLASMA_ADBC_ERROR_MAX] = {0};
    uint64_t prc = plasma_adbc_params_push(handle, (uint64_t)(uintptr_t)&schema, (uint64_t)(uintptr_t)&array, perr, sizeof perr);
    if (array.release) array.release(&array);
    if (prc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) {
      status = plasma_adbc_query_error(error, prc, (const char *)perr);
      break;
    }
  }
  if (schema.release) schema.release(&schema);
  if (stream->release) stream->release(stream);
  if (status != ADBC_STATUS_OK) {
    plasma_adbc_params_close(handle);
    return status;
  }
  state->stream = handle;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementGetParameterSchema(struct AdbcStatement *statement, struct ArrowSchema *schema, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement ? statement->private_data : NULL;
  if (!state) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!schema) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "schema is NULL");
  if (!state->query) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "no SQL query set; call AdbcStatementSetSqlQuery first");
  struct plasma_adbc_sbuf req = {0};
  if (plasma_adbc_sb_puts(&req, "{\"sql\":") != 0 || plasma_adbc_sb_json_str(&req, state->query) != 0 || plasma_adbc_sb_puts(&req, "}") != 0) {
    plasma_adbc_sb_free(&req);
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  memset(schema, 0, sizeof *schema);
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_params_schema((const uint8_t *)req.data, req.len, (uint64_t)(uintptr_t)schema,
                                          (uint64_t)(uintptr_t)&plasma_adbc_release_schema,
                                          (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
  plasma_adbc_sb_free(&req);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementExecuteQuery(struct AdbcStatement *statement, struct ArrowArrayStream *out, int64_t *rows_affected, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *stmt = statement->private_data;
  if (!stmt) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  // A bulk ingest: a target table is set and no SQL query is. (A set query wins, so a statement can ingest
  // and then run SQL on the same statement.)
  if (!stmt->query && stmt->ingest_table) {
    return plasma_adbc_statement_ingest(stmt, out, rows_affected, error);
  }
  if (!stmt->query)
    return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "no SQL query set; call AdbcStatementSetSqlQuery first, or set an ingest target table");
  if (stmt->result) {
    plasma_adbc_result_close(stmt->result);
    stmt->result = 0;
  }
  if (stmt->bind || stmt->stream || !out) {
    // A statement with bound parameters, or one run for its effect only (out is NULL, as
    // AdbcStatementExecuteUpdate does): run it on the connection's session.
    struct plasma_adbc_sbuf req = {0};
    if (plasma_adbc_run_request(&req, stmt->connection ? stmt->connection->session : 0, stmt->query, stmt->bind, stmt->stream) != 0) {
      plasma_adbc_sb_free(&req);
      return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
    }
    uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
    if (out) {
      struct ArrowSchema schema;
      struct ArrowArray array;
      memset(&schema, 0, sizeof schema);
      memset(&array, 0, sizeof array);
      uint64_t rc = plasma_adbc_session_query((const uint8_t *)req.data, req.len, (uint64_t)(uintptr_t)&schema, (uint64_t)(uintptr_t)&array,
                                             (uint64_t)(uintptr_t)&plasma_adbc_release_schema, (uint64_t)(uintptr_t)&plasma_adbc_release_array, err, sizeof err);
      plasma_adbc_sb_free(&req);
      if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
      if (rows_affected) *rows_affected = -1;
      return plasma_adbc_oneshot_stream(out, &schema, &array, error);
    }
    uint64_t rows = 0;
    uint64_t rc = plasma_adbc_session_exec((const uint8_t *)req.data, req.len, &rows, err, sizeof err);
    plasma_adbc_sb_free(&req);
    if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
    if (rows_affected) *rows_affected = (int64_t)rows;
    return ADBC_STATUS_OK;
  }
  size_t qlen = strlen(stmt->query);
  uint64_t handle = 0;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_open((const uint8_t *)stmt->query, qlen, stmt->connection ? stmt->connection->session : 0, &handle, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  stmt->result = handle;
  if (rows_affected) *rows_affected = -1;
  struct PlasmaAdbcStream *stream = calloc(1, sizeof *stream);
  if (!stream) {
    plasma_adbc_result_close(handle);
    stmt->result = 0;
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "out of memory");
  }
  stream->statement = stmt;
  stream->handle = handle;
  out->get_schema = PlasmaAdbcStreamGetSchema;
  out->get_next = PlasmaAdbcStreamGetNext;
  out->get_last_error = PlasmaAdbcStreamGetLastError;
  out->release = PlasmaAdbcStreamRelease;
  out->private_data = stream;
  return ADBC_STATUS_OK;
}

static AdbcStatusCode PlasmaAdbcStatementRelease(struct AdbcStatement *statement, struct AdbcError *error) {
  (void)error;
  if (!statement) return ADBC_STATUS_OK;
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *state = statement->private_data;
  if (state) {
    if (state->result) plasma_adbc_result_close(state->result);
    if (state->bind) plasma_adbc_params_close(state->bind);
    if (state->stream) plasma_adbc_params_close(state->stream);
    free(state->query);
    free(state->ingest_table);
    free(state->ingest_db_schema);
    free(state->ingest_mode);
    free(state);
    statement->private_data = NULL;
  }
  return ADBC_STATUS_OK;
}

AdbcStatusCode plasma_adbc_driver_init(int version, void *driver, struct AdbcError *error) {
  if (version != ADBC_VERSION_1_0_0 && version != ADBC_VERSION_1_1_0) {
    return plasma_adbc_set_error(error, ADBC_STATUS_NOT_IMPLEMENTED,
                                  "only ADBC versions 1.0.0 and 1.1.0 are supported, got %d", version);
  }
  struct AdbcDriver *d = (struct AdbcDriver *)driver;
  if (!d) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "driver is NULL");
  // A 1.0.0 caller passes a shorter struct; never write past the size its version covers.
  size_t size = version >= ADBC_VERSION_1_1_0 ? ADBC_DRIVER_1_1_0_SIZE : ADBC_DRIVER_1_0_0_SIZE;
  memset(d, 0, size);
  d->release = PlasmaAdbcDriverRelease;
  d->DatabaseNew = PlasmaAdbcDatabaseNew;
  d->DatabaseInit = PlasmaAdbcDatabaseInit;
  d->DatabaseSetOption = PlasmaAdbcDatabaseSetOption;
  d->DatabaseRelease = PlasmaAdbcDatabaseRelease;
  d->ConnectionNew = PlasmaAdbcConnectionNew;
  d->ConnectionInit = PlasmaAdbcConnectionInit;
  d->ConnectionSetOption = PlasmaAdbcConnectionSetOption;
  d->ConnectionGetInfo = PlasmaAdbcConnectionGetInfo;
  d->ConnectionGetObjects = PlasmaAdbcConnectionGetObjects;
  d->ConnectionGetTableSchema = PlasmaAdbcConnectionGetTableSchema;
  d->ConnectionGetTableTypes = PlasmaAdbcConnectionGetTableTypes;
  d->ConnectionRelease = PlasmaAdbcConnectionRelease;
  d->ConnectionCommit = PlasmaAdbcConnectionCommit;
  d->ConnectionRollback = PlasmaAdbcConnectionRollback;
  d->StatementNew = PlasmaAdbcStatementNew;
  d->StatementSetSqlQuery = PlasmaAdbcStatementSetSqlQuery;
  d->StatementSetOption = PlasmaAdbcStatementSetOption;
  d->StatementBind = PlasmaAdbcStatementBind;
  d->StatementBindStream = PlasmaAdbcStatementBindStream;
  d->StatementPrepare = PlasmaAdbcStatementPrepare;
  d->StatementExecuteQuery = PlasmaAdbcStatementExecuteQuery;
  d->StatementGetParameterSchema = PlasmaAdbcStatementGetParameterSchema;
  d->StatementRelease = PlasmaAdbcStatementRelease;
  return ADBC_STATUS_OK;
}
