# Storage

`pkg/libs/objstore` gives every storage backend the same interface, `ObjectStore`.

| Backend | Read | Write | Status |
|---|---|---|---|
| [Local files](#local-files) | Yes | Yes | Works |
| [HTTP and HTTPS](#http-and-https) | Yes | No | Tested with a fake client only, not with a real server |
| [S3](#s3) | Yes | Yes | Tested with a fake server only. Cannot connect to a real one yet |
| [Azure Blob and ADLS Gen2](#azure-blob-and-adls-gen2) | Yes | Yes | Tested with a fake transport only. Entra ID tokens are passed through, not acquired |
| Google Cloud Storage | No | No | Not there yet |

:::{note}
Queries do not use these backends yet. In Python and SQL, Plasma reads and writes local files only. This page
describes the Blood library.
:::

:::{warning}
Remote backends are **not for production** until Blood's TLS is audited or replaced
([why](../internals/design.md#remote-storage-and-tls)). Do not send credentials or sensitive data with them.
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

## HTTP and HTTPS

`Http` reads files from a web server. Every key is a path below `base_url`:

```text
let root = objstore.HttpRoot.open(objstore.HttpConfig { base_url: "https://data.example.com/wh" })?
provide { http.Client.Live, objstore.Http(move root) } {
    let bytes = objstore.ObjectStore.get_range("fact.parquet", 0, 4096)?
}
```

`HttpConfig` also takes `headers` and a `bearer` token, which go with every request. Writing, deleting and
listing fail, so `glob` does not work on this backend.

## S3

`S3` reads, writes and lists the objects of one bucket, on AWS or on a server with the same API. It signs
every request with AWS Signature Version 4.

It sends requests through a service called `Transport`. The only `Transport` so far is the fake one in the
tests, so it cannot reach a real server yet.

`S3Config.from_env()` reads the settings from environment variables:

| Variable | Meaning |
|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | The credentials. Required |
| `AWS_S3_BUCKET` | The bucket. Required |
| `AWS_SESSION_TOKEN` | The token of temporary credentials |
| `AWS_REGION` or `AWS_DEFAULT_REGION` | The region. The default is `us-east-1` |
| `AWS_ENDPOINT_URL_S3` or `AWS_ENDPOINT_URL` | The address of the server, such as `http://localhost:9000`. The default is AWS |
| `AWS_S3_PREFIX` | A folder in the bucket. Keys are then relative to it |

## Azure Blob and ADLS Gen2

`Azure` reads, writes and lists the objects of one container (Blob storage) or filesystem (ADLS Gen2, whose
hierarchical namespace uses the same REST shape). It authenticates every request with the account key
(Shared Key: an HMAC-SHA256 over the string-to-sign, sent as `Authorization: SharedKey <account>:<signature>`),
with an Entra ID bearer token for ADLS Gen2, or with a SAS token in the request URL.

Like S3, it sends requests through a `Transport`. The only `Transport` so far is the fake one in the tests, so
it cannot reach a real server yet.

`AzureConfig.from_env()` reads the settings from environment variables:

| Variable | Meaning |
|---|---|
| `AZURE_STORAGE_ACCOUNT` | The storage account name. Required |
| `AZURE_STORAGE_CONTAINER` | The container or filesystem. Required |
| `AZURE_STORAGE_ENDPOINT` | The address, such as Azurite `http://127.0.0.1:10000/devstoreaccount1`. The default is `https://<account>.blob.core.windows.net`, or `…dfs.core.windows.net` for ADLS Gen2 |
| `AZURE_STORAGE_SERVICE` | `blob` (the default) or `adls` for ADLS Gen2 |
| `AZURE_STORAGE_ACCOUNT_KEY` | The base64 account key; requests are Shared Key signed |
| `AZURE_STORAGE_BEARER_TOKEN` | An Entra ID token, used when no account key is set. The caller acquires and refreshes it |
| `AZURE_STORAGE_SAS_TOKEN` | A SAS token, appended to every request URL, used when neither key nor token is set |
| `AZURE_STORAGE_PREFIX` | A folder in the container. Keys are then relative to it |
| `AZURE_STORAGE_API_VERSION` | The `x-ms-version` header. The default is `2024-08-04` |

```text
let config = objstore.AzureConfig.from_env()?
provide { <a Transport transport>, std.sys.Clock.Live, objstore.Azure(config) } {
    let bytes = objstore.ObjectStore.get("sales/part-0.parquet", 1 << 30)?
}
```

Against the Azurite emulator, set `AZURE_STORAGE_ENDPOINT` to `http://127.0.0.1:10000/devstoreaccount1`,
`AZURE_STORAGE_ACCOUNT` to `devstoreaccount1` and `AZURE_STORAGE_ACCOUNT_KEY` to the well-known development
key the emulator accepts.

On Blob, `put` is `Put Blob` and multipart uploads are block blobs (`Put Block` with the part number as the
block ID, then `Put Block List`; aborting sends nothing, because uncommitted blocks are garbage-collected
after seven days). On ADLS Gen2, `put` creates the file, appends the body and flushes it. `Create` mode maps
`409 BlobAlreadyExists` / `PathAlreadyExists` to `AlreadyExists`. Listings are the container listing (XML on
Blob, JSON on ADLS Gen2). HTTPS endpoints go over Blood's unaudited TLS: **not for production** until it is
audited or replaced.

## Reading many ranges

A remote request is slow to start, so do not send one per small read. `get_ranges` takes all ranges you need
from one object, merges those that lie close together, and reads ahead:

```text
let limiter = objstore.RangeLimiter.new(objstore.REMOTE_IN_FLIGHT)
let parts = objstore.get_ranges("fact.parquet", [(0, 4096), (1048576, 512)], objstore.RangeOptions.remote(), limiter)?
```

Use one limiter per store: it limits how many requests run at the same time.
