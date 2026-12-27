# Storage

`pkg/libs/objstore` gives every storage backend the same interface, `ObjectStore`. Only the backend
for local files exists.

:::{note}
Plasma does not read or write through this interface yet: there is no scan operator. This page
describes the Blood library.
:::

:::{warning}
There are no remote backends (S3, GCS, Azure, HTTP) yet. When they arrive they are **not for
production** until Blood's TLS is audited or replaced
([why](../internals/design.md#remote-storage-and-tls)).
:::

## Operations

A store holds objects, each named by a key such as `sales/2024/part-0.parquet`.

| Operation | What it does |
|---|---|
| `get(key, limit)` | Reads a whole object. Fails with `TooLarge` above `limit` bytes. |
| `get_range(key, offset, len)` | Reads exactly `len` bytes. Fails with `InvalidRange` if any of them lies past the end. |
| `head(key)` | Returns the key, size and modification time. |
| `put(key, bytes, mode)` | Writes a whole object. `Overwrite` replaces an existing object, `Create` fails with `AlreadyExists`. |
| `delete(key)` | Removes an object. Deleting a missing object succeeds. |
| `list(prefix, depth, cursor, limit)` | Returns one page of objects. |
| `create_multipart`, `put_part`, `complete_multipart`, `abort_multipart` | Write a large object in parts. |

`ObjectStore` is a Blood service, so code asks for it with `needs { objstore.ObjectStore }` and the
caller chooses the backend:

```text
let root = objstore.LocalRoot.open("/data")?
provide { objstore.Local(move root) } {
    for file in objstore.glob("sales/**/*.parquet")? {
        let start = objstore.ObjectStore.get_range(file.key, 0, 4)?
    }
}
```

### Errors

`NotFound`, `PermissionDenied`, `AlreadyExists`, `InvalidRange`, `TooLarge`, `InvalidKey` and
`InvalidUpload` carry the key they are about. `InvalidPattern` carries the pattern. Anything else,
such as a full disk, is `Failed` with the key and the reason.

### Listing

A prefix is plain text, as in S3: `data` matches `data/a` and `database`, while `data/` matches only
what is below `data`. Objects come back in the byte order of their whole keys, so `a.txt` comes
before `a/b`.

`Recursive` returns every object below the prefix. `Shallow` stops at the next `/` and returns the
part up to it in `prefixes`. If a page has a `next` cursor, pass it to the next call; a page can be
shorter than the limit and still have one. `list_all(prefix)` reads every page.

### Glob patterns

`glob(pattern)` returns the matching objects in key order, and an empty list if nothing matches.

| Pattern | Matches |
|---|---|
| `*` | any characters except `/`, including none |
| `?` | one character except `/` |
| `[abc]`, `[a-z]` | one character from the list or range |
| `[!abc]`, `[^abc]` | one character not in the list, and not `/` |
| `**` | as a whole segment: any number of segments, including none. At the end of a pattern: at least one |

- Matching is case-sensitive, and names that start with a dot are matched like any other.
- Inside a longer segment, as in `a**b`, `**` means the same as `*`.
- There is no escape character. Write `[*]`, `[?]` or `[[]` for a literal `*`, `?` or `[`.
- `{a,b}` is not supported and matches those characters literally.
- Patterns are relative to the store root. A leading `/`, an empty, `.` or `..` segment, or a `[`
  without `]` is an error.

### Multipart uploads

Parts have numbers from 1 to 10000 and can be uploaded in any order. Uploading a number again gives a
new part. `complete_multipart` takes the parts to use, in ascending order, and only then does the
object appear. Remote stores set a minimum part size (5 MiB on S3, except for the last part); the
local store does not.

## Local files

`LocalRoot.open(path)` picks the directory the store lives in, and keys are paths below it.

### Paths and symbolic links

Keys are relative and use `/`. A key is refused if it is empty, starts or ends with `/`, contains `//`,
a `.` or `..` segment or a NUL character, or has a segment starting with `.objstore-`, which the store
uses for unfinished writes.

The root itself may be a symbolic link. Links below the root are never followed, even if they point
inside it:

- using a key that is a link or passes through one fails with `InvalidKey`;
- listings and `**`, `*`, `?` and `[..]` skip links. A name spelled out in a pattern that turns out
  to be a link is an error.

To read linked data, open the directory the link points to as the root.

The check happens just before the file is opened. It does not protect against another process that can
write inside the root and swaps a directory for a link at that moment, so do not use the store as a
sandbox against such a process.

Listings also skip pipes, sockets and devices. A file name that is not valid UTF-8 fails the listing,
because leaving the file out would silently lose data.

### Writes

`put` writes a temporary file next to the target, flushes it to disk and then renames it, so readers
see the old object or the new one and never a partial one. Overwriting keeps the file's permission
bits. `Create` uses a hard link instead of a rename, so it needs a file system that supports them.

Multipart uploads collect parts in a hidden directory in the root, and completing one copies them into
a single file before the rename. Aborting removes the directory. A process that is killed can leave
`.objstore-*` files behind; the store never lists them, and they can be deleted when nothing is
writing.

Directories are created as needed and are not removed when they become empty. A `Shallow` listing shows
empty directories.

### Reads

Files are read with positioned reads (`pread`), not memory maps. If another process truncates a mapped
file, touching the lost pages kills the whole process with `SIGBUS`, and Blood cannot turn that into an
error. With positioned reads a file that shrinks during a read is a `Failed` error.

Each call opens the file again. If a file is replaced between two `get_range` calls, they read
different versions.
