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

extern uint64_t plasma_adbc_open(const uint8_t *query_ptr, size_t query_len, uint64_t *handle, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_result_schema(uint64_t handle, uint64_t out_schema, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_adbc_result_next(uint64_t handle, uint64_t out_array, uint64_t release_schema, uint64_t release_array, bool *more, uint8_t *error_ptr, size_t error_len);
extern void plasma_adbc_result_close(uint64_t handle);
extern void plasma_adbc_release_schema(uint64_t schema);
extern void plasma_adbc_release_array(uint64_t array);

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
};

struct PlasmaAdbcStatement {
  struct PlasmaAdbcConnection *connection;
  char *query;
  uint64_t result;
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
// happened instead of a clean error return.
static AdbcStatusCode plasma_adbc_query_error(struct AdbcError *error, uint64_t rc, const char *err) {
  int32_t trap = plasma_adbc_rt_int("blood_last_trap_code");
  if (trap != 0) {
    const char *msg = plasma_adbc_rt_msg("blood_last_trap_msg");
    return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "plasma stopped: %s", msg ? msg : "unknown trap");
  }
  return plasma_adbc_set_error(error, ADBC_STATUS_INTERNAL, "plasma: %s", err[0] ? err : "query failed (rc=%llu)", (unsigned long long)rc);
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
  (void)statement;
  (void)value;
  return plasma_adbc_set_error(error, ADBC_STATUS_NOT_FOUND, "statement option '%s' is not supported", key ? key : "(null)");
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

static AdbcStatusCode PlasmaAdbcStatementExecuteQuery(struct AdbcStatement *statement, struct ArrowArrayStream *out, int64_t *rows_affected, struct AdbcError *error) {
  plasma_adbc_thread();
  struct PlasmaAdbcStatement *stmt = statement->private_data;
  if (!stmt) return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_STATE, "statement is not initialized");
  if (!stmt->query)
    return plasma_adbc_set_error(error, ADBC_STATUS_INVALID_ARGUMENT, "no SQL query set; call AdbcStatementSetSqlQuery first");
  if (stmt->result) {
    plasma_adbc_result_close(stmt->result);
    stmt->result = 0;
  }
  size_t qlen = strlen(stmt->query);
  uint64_t handle = 0;
  uint8_t err[PLASMA_ADBC_ERROR_MAX] = {0};
  uint64_t rc = plasma_adbc_open((const uint8_t *)stmt->query, qlen, &handle, err, sizeof err);
  if (rc != 0 || plasma_adbc_rt_int("blood_last_trap_code") != 0) return plasma_adbc_query_error(error, rc, (const char *)err);
  stmt->result = handle;
  if (rows_affected) *rows_affected = -1;
  if (!out) {
    plasma_adbc_result_close(handle);
    stmt->result = 0;
    return ADBC_STATUS_OK;
  }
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
    free(state->query);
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
  d->ConnectionRelease = PlasmaAdbcConnectionRelease;
  d->ConnectionCommit = PlasmaAdbcConnectionCommit;
  d->ConnectionRollback = PlasmaAdbcConnectionRollback;
  d->StatementNew = PlasmaAdbcStatementNew;
  d->StatementSetSqlQuery = PlasmaAdbcStatementSetSqlQuery;
  d->StatementSetOption = PlasmaAdbcStatementSetOption;
  d->StatementPrepare = PlasmaAdbcStatementPrepare;
  d->StatementExecuteQuery = PlasmaAdbcStatementExecuteQuery;
  d->StatementRelease = PlasmaAdbcStatementRelease;
  return ADBC_STATUS_OK;
}
