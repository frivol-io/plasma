# C API

`libplasma` is Plasma as a shared library with a C API. The Python package and the ADBC driver use it, and
you can call it from any language that can call C.

## Build it

```bash
just build-capi
```

This writes the library and the header to `build/`: `libplasma.so` (`libplasma.dylib` on macOS) and
`plasma.h`.

## Example

Run a query and read its rows as an
[Arrow C stream](https://arrow.apache.org/docs/format/CStreamInterface.html):

```c
#include <stdio.h>
#include <string.h>
#include "plasma.h"

// The structs of the Arrow C interfaces. Copy them from the Arrow
// documentation, or use the header of an Arrow library.
struct ArrowArray {
  int64_t length, null_count, offset, n_buffers, n_children;
  const void **buffers;
  struct ArrowArray **children;
  struct ArrowArray *dictionary;
  void (*release)(struct ArrowArray *);
  void *private_data;
};

struct ArrowArrayStream {
  int (*get_schema)(struct ArrowArrayStream *, void *out);
  int (*get_next)(struct ArrowArrayStream *, struct ArrowArray *out);
  const char *(*get_last_error)(struct ArrowArrayStream *);
  void (*release)(struct ArrowArrayStream *);
  void *private_data;
};

int main(void) {
  const char *request =
      "{\"query\": \"SELECT 6 * 7 AS answer\","
      " \"files\": [], \"tables\": []}";
  char error[1024];
  uint64_t result;
  uint64_t failed = plasma_sql_open(
      (const uint8_t *)request, strlen(request), NULL, 0, NULL, 0,
      &result, (uint8_t *)error, sizeof error);
  if (blood_last_trap_code()) {
    fprintf(stderr, "engine error: %s\n", blood_last_trap_msg());
    return 1;
  }
  if (failed) {
    fprintf(stderr, "%.*s\n", (int)failed, error);
    return 1;
  }

  struct ArrowArrayStream stream;
  failed = plasma_result_stream(
      result, (uint64_t)&stream, (uint8_t *)error, sizeof error);
  if (failed) {
    fprintf(stderr, "%.*s\n", (int)failed, error);
    plasma_result_close(result);
    return 1;
  }
  struct ArrowArray batch;
  while (stream.get_next(&stream, &batch) == 0 && batch.release) {
    const int32_t *answers = batch.children[0]->buffers[1];
    for (int64_t i = 0; i < batch.length; i++)
      printf("%d\n", answers[i]);
    batch.release(&batch);
  }
  const char *message = stream.get_last_error(&stream);
  if (message) fprintf(stderr, "%s\n", message);
  stream.release(&stream);
  return message ? 1 : 0;
}
```

```bash
cc example.c -Ibuild -Lbuild -lplasma -o example
LD_LIBRARY_PATH=build ./example   # prints 42
```

## Rules

- **Text** goes in as UTF-8 bytes with a length. It does not need to end with a zero byte.
- **Requests** are JSON.
- **Errors:** a function that can fail returns 0 if it worked. Otherwise it returns the length of the message
  that it wrote into `error`, cut off at `error_len` bytes. The message does not end with a zero byte.
  `plasma_frame_explain` is the exception: it returns the length of the plan, and 0 if it failed.
- **Error codes:** after a call that failed, `plasma_last_error_code()` on the same thread returns one of the
  [codes](#error-codes). Use the code in your program and show the message to people: messages can change,
  codes do not. A call that works does not reset the code, so check first whether the call failed.
- **Bugs in the engine** stop the call and make it return 0. Check `blood_last_trap_code()` on the same thread
  after each call: it is 0 if all went well. `blood_last_trap_msg()` has the message.
- **Handles** are numbers for results, sessions and bound parameters. Close each one once. Closing it again does
  nothing, and any other call with a closed handle returns an error.
- **Arrow structs** go in and out as addresses, cast to `uint64_t`. Tables that you pass in stay yours: release
  them after the call. What you get out is yours too: call its `release` callback when you are done.
- **Release callbacks:** functions that fill an `ArrowSchema` or `ArrowArray` take the addresses of
  `plasma_arrow_release_schema` and `plasma_arrow_release_array`, and store them in the struct.
- **Threads:** you can call from several threads at once. On a thread that you started yourself, call
  `blood_thread_enter()` once before the first call. One result can be read by one thread at a time.

## Error codes

| Code | Meaning |
|---|---|
| 1 | The call is wrong: a malformed request, a closed handle, or Arrow data that Plasma cannot take |
| 2 | The SQL or dataframe query is wrong: a syntax error, an unknown table or column, or a wrong type |
| 3 | The table or view that a call describes, writes to or drops does not exist |
| 4 | The table or view that a call makes is there already |
| 5 | The query stopped while it ran, such as a division by zero, not enough memory or a damaged file |
| 6 | A file or folder cannot be opened, read or written, or a Delta table cannot be read |
| 7 | The session was cancelled |

## Functions

Queries. See [Running a query](interop.md#running-a-query) for the request.

| Function | Does |
|---|---|
| `plasma_sql` | Runs a query and returns all rows as one record batch |
| `plasma_sql_open` | Starts a query and returns a result, to read one batch at a time |
| `plasma_sql_script` | Runs several statements and returns the rows of the last query |

Results of `plasma_sql_open`:

| Function | Does |
|---|---|
| `plasma_result_stream` | Turns the result into an `ArrowArrayStream`, which then owns it |
| `plasma_result_schema` | Returns the columns |
| `plasma_result_rows` | Counts the rows. This runs the rest of the query and keeps its rows in memory |
| `plasma_result_next` | Returns the next record batch |
| `plasma_result_close` | Frees the result. Do not call it after `plasma_result_stream` |

Progress of a running query. See [Progress](interop.md#progress).

| Function | Does |
|---|---|
| `plasma_progress_open` | Returns a handle to follow one query with |
| `plasma_progress_read` | Says how far the query is. Call it from another thread |
| `plasma_progress_close` | Frees the handle |

Dataframe queries. See
[Dataframe queries and their plans](interop.md#dataframe-queries-and-their-plans).

| Function | Does |
|---|---|
| `plasma_frame` | Runs a dataframe query and returns all rows as one record batch |
| `plasma_frame_sink` | Runs a dataframe query and writes the rows to a file |
| `plasma_frame_explain` | Returns the plan of a dataframe query as text or JSON |

Sessions, which keep tables between queries. See
[Sessions and catalog metadata](interop.md#sessions-and-catalog-metadata).

| Function | Does |
|---|---|
| `plasma_session_open` | Opens a session on a folder |
| `plasma_session_sql_open` | Runs a statement of any kind and returns a handle to its result, like `plasma_sql_open` |
| `plasma_session_query` | Runs a query in the session |
| `plasma_session_exec` | Runs a statement and returns the number of rows it changed |
| `plasma_session_ingest` | Writes bound rows to a table |
| `plasma_session_cancel` | Asks the running statement to stop |
| `plasma_session_cancelled` | Says whether a cancel is waiting, and clears it. Cannot fail |
| `plasma_session_close` | Closes the session |
| `plasma_meta_objects` | Lists catalogs, schemas, tables and columns |
| `plasma_meta_table_types` | Lists the kinds of tables |
| `plasma_meta_table_schema` | Returns the columns of a table |
| `plasma_meta_statistics` | Returns row counts and column statistics |

Parameters. See
[Statements with bound parameters and ingest](interop.md#statements-with-bound-parameters-and-ingest).

| Function | Does |
|---|---|
| `plasma_params_open` | Binds the rows of one record batch |
| `plasma_params_stream_open` | Starts a set of rows that arrives in several batches |
| `plasma_params_push` | Adds a batch to that set |
| `plasma_params_schema` | Returns the parameters of a query |
| `plasma_params_close` | Frees the bound rows |

Other:

| Function | Does |
|---|---|
| `plasma_abi_version` | Returns the version of the C API. It goes up with every change to a function |
| `plasma_last_error_code` | Returns the [code](#error-codes) of the last error on this thread, or 0 if there was none |
| `plasma_arrow_release_schema`, `plasma_arrow_release_array` | Release callbacks to pass to other functions |
| `plasma_arrow_roundtrip` | Reads an Arrow array and returns a copy, to test your bindings |
