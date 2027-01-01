# Storage

`pkg/libs/objstore` gives every storage backend the same interface, `ObjectStore`.

| Backend | Read | Write | Status |
|---|---|---|---|
| [Local files](#local-files) | Yes | Yes | Works |
| [HTTP and HTTPS](#http-and-https) | Yes | No | Tested against a local HTTPS server, over aws-lc and over Blood's own TLS |
| [S3](#s3) | Yes | Yes | Tested in CI against a local S3 server that checks signatures (`just s3`), and over aws-lc TLS |
| [Azure Blob and ADLS Gen2](#azure-blob-and-adls-gen2) | Yes | Yes | Tested end to end over aws-lc TLS against a local test server; unit tests use a fake transport. Entra ID tokens are passed through, not acquired |
| [Google Cloud Storage](#google-cloud-storage) | Yes | Yes | Tested with a fake transport only. Multipart uploads are not supported |

:::{note}
Queries do not use these backends yet. In Python and SQL, Plasma reads and writes local files only. This page
describes the Blood library.
:::

:::{warning}
Remote backends are **not for production**: the default TLS path is Blood's own, which is unaudited, and the
aws-lc path (`pkg/libs/awslc`) uses a vetted library but is not audited end to end either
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
local store does not. The GCS backend does not support multipart uploads; `put` writes the whole
object.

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
provide { tls.awslc.Sys, tls.awslc.Live, std.sys.Net.Live, std.sys.Dns.Live, std.sys.Clock.Live, std.sys.TlsRoots.Empty } {
    provide { awslc.Http(objstore.HttpConfig { base_url: "https://data.example.com/wh", tls: .AwsLc }, awslc.Config { roots: .System }) } {
        let bytes = objstore.ObjectStore.get_range("fact.parquet", 0, 4096)?
    }
}
```

`HttpConfig` also takes `headers` and a `bearer` token, which go with every request. Writing, deleting and
listing fail, so `glob` does not work on this backend.

`awslc.Http` opens a connection for every request and does not retry. To keep connections open and retry failed
requests, provide Blood's own HTTP client under `objstore.Http`, with aws-lc as its TLS library:

```text
let root = objstore.HttpRoot.open(objstore.HttpConfig { base_url: "https://data.example.com/wh" })?
let retry = http.RetryConfig.backoff(http.BackoffOptions { attempts: 3, base_ms: 100 })
provide { tls.awslc.Sys, tls.awslc.Live, std.sys.Host, std.tasks.Tasks = std.tasks.PoolTasks } {
    provide { http.DnsLookup, http.Client.Live, http.Client.Retry(move retry), objstore.Http(move root) } {
        let bytes = objstore.ObjectStore.get_range("fact.parquet", 0, 4096)?
    }
}
```

This client trusts the certificates that the operating system trusts. It retries connection errors and the
statuses 408, 425, 429, 500, 502, 503 and 504, and waits as long as a `Retry-After` header asks. An error in the
middle of a response body is not retried.

## TLS backends

Remote backends send every request through the `objstore.Transport` service (one buffered request/response
exchange). The `tls` field of `S3Config`, `HttpConfig` and `AzureConfig` selects which TLS library verifies
HTTPS connections, and the choice is honored where the transport is provided:

- `.Blood` (the default): provide `objstore.HttpTransport` next to an `http.Client`, for example
  `provide { http.Client.Live, objstore.HttpTransport, objstore.S3(config) } { ... }`. This runs over
  Blood's own TLS, which is **unaudited and not for production**.
- `.AwsLc`: use the wrappers in `pkg/libs/awslc`, which provide `awslc.Transport` (AWS-LC through Blood
  FFI, with full certificate verification against `awslc.Config.roots`: `.System`, `.Pem { bytes }` or
  `.Ders { certs }`) under the inner store layer — for example
  `provide { awslc.S3(config, awslc.Config { roots: .System }) } { ... }`. Because FFI can only be provided
  at a root, the aws-lc layers must be wired there too:
  `provide { tls.awslc.Sys, tls.awslc.Live, std.sys.Net.Live, std.sys.Dns.Live, std.sys.Clock.Live, std.sys.TlsRoots.Empty }`.

The aws-lc path uses a vetted crypto library (AWS-LC, via pinned prebuilt archives in Blood's `tls.awslc`
package) and its certificate verification is tested against a local server: a self-signed certificate fails
without the CA configured and succeeds with it, and hostname mismatch and expiry fail. It is still **not
audited end to end, so the not-for-production warning above applies to both backends** until the audit lands.

## S3

`S3` reads, writes and lists the objects of one bucket, on AWS or on a server with the same API. It signs
every request with AWS Signature Version 4.

It sends requests through the `objstore.Transport` service; see [TLS backends](#tls-backends) for how to
provide one. With `tls: .AwsLc` the `awslc.S3` wrapper provides an aws-lc transport that verifies certificates;
with the default `tls: .Blood` provide `objstore.HttpTransport` and an `http.Client` yourself.

`S3Config.from_env()` reads the settings from environment variables:

| Variable | Meaning |
|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | The credentials. Required |
| `AWS_S3_BUCKET` | The bucket. Required |
| `AWS_SESSION_TOKEN` | The token of temporary credentials |
| `AWS_REGION` or `AWS_DEFAULT_REGION` | The region. The default is `us-east-1` |
| `AWS_ENDPOINT_URL_S3` or `AWS_ENDPOINT_URL` | The address of the server, such as `http://localhost:9000`. The default is AWS |
| `AWS_S3_PREFIX` | A folder in the bucket. Keys are then relative to it |

### Credentials

`S3Config.find()` reads the same variables, but the access keys are not required. It looks for credentials in
these places and uses the first that has them:

1. **Environment variables:** `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, with an optional
   `AWS_SESSION_TOKEN`.
2. **Web identity**, which Kubernetes on AWS and GitHub Actions use: the role in `AWS_ROLE_ARN` and the token in
   the file `AWS_WEB_IDENTITY_TOKEN_FILE`. AWS STS exchanges the token for temporary credentials.
   `AWS_ENDPOINT_URL_STS` gives another address for STS.
3. **AWS config files:** the profile `AWS_PROFILE`, or `default`, in `~/.aws/credentials` and `~/.aws/config`.
   `AWS_SHARED_CREDENTIALS_FILE` and `AWS_CONFIG_FILE` give other paths. The profile can also set the region.
4. **Instance metadata** of an EC2 instance (IMDSv2). Set `AWS_EC2_METADATA_DISABLED=true` to skip it.

If a place has only part of what it needs, such as a key without a secret, `find` fails and says what is
missing. It does not go on to the next place.

A profile that uses single sign-on, `source_profile` or `credential_process` does not work yet. Run
`aws configure export-credentials --profile NAME --format env` and set the variables that it prints.

`find` returns the configuration and the time the credentials expire, or `None` if they do not:

```text
let (config, expires) = objstore.S3Config.find()?
```

An open `S3` store keeps its credentials. For work that takes longer, call `find` again before `expires` and
open a new store.

The instance metadata service uses plain HTTP on a private address, which `http.Client.Live` refuses. Use
`awslc.Transport`, or an `http.Client.Reactor` that allows both.

## Azure Blob and ADLS Gen2

`Azure` reads, writes and lists the objects of one container (Blob storage) or filesystem (ADLS Gen2, whose
hierarchical namespace uses the same REST shape). It authenticates every request with the account key
(Shared Key: an HMAC-SHA256 over the string-to-sign, sent as `Authorization: SharedKey <account>:<signature>`),
with an Entra ID bearer token for ADLS Gen2, or with a SAS token in the request URL.

Like S3, it sends requests through the `objstore.Transport` service; see [TLS backends](#tls-backends) for
how to provide one (`awslc.Azure` for `tls: .AwsLc`, `objstore.HttpTransport` plus an `http.Client` for the
default `tls: .Blood`).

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
provide { tls.awslc.Sys, tls.awslc.Live, std.sys.Net.Live, std.sys.Dns.Live, std.sys.Clock.Live, std.sys.TlsRoots.Empty } {
    provide { awslc.Azure(config, awslc.Config { roots: .System }) } {
        let bytes = objstore.ObjectStore.get("sales/part-0.parquet", 1 << 30)?
    }
}
```

Against the Azurite emulator, set `AZURE_STORAGE_ENDPOINT` to `http://127.0.0.1:10000/devstoreaccount1`,
`AZURE_STORAGE_ACCOUNT` to `devstoreaccount1` and `AZURE_STORAGE_ACCOUNT_KEY` to the well-known development
key the emulator accepts.

On Blob, `put` is `Put Blob` and multipart uploads are block blobs (`Put Block` with the part number as the
block ID, then `Put Block List`; aborting sends nothing, because uncommitted blocks are garbage-collected
after seven days). On ADLS Gen2, `put` creates the file, appends the body and flushes it. `Create` mode maps
`409 BlobAlreadyExists` / `PathAlreadyExists` to `AlreadyExists`. Listings are the container listing (XML on
Blob, JSON on ADLS Gen2). HTTPS endpoints go over the configured TLS backend (see
[TLS backends](#tls-backends)): Blood's unaudited TLS by default, aws-lc with certificate verification via
`pkg/libs/awslc` — both **not for production** until audited.

## Google Cloud Storage

`Gcs` reads, writes and lists the objects of one bucket over the [XML
API](https://cloud.google.com/storage/docs/xml-api/overview), addressed path-style:
`<endpoint>/<bucket>/<key>`. Every request is authenticated with an HMAC interoperability key
([HMAC keys](https://cloud.google.com/storage/docs/authentication/hmackeys)): an HMAC-SHA256 over the
string-to-sign — the verb, the `Content-MD5`, `Content-Type` and `Date` header values, the sorted `x-goog-*`
headers, and the request path with its percent-encoding — sent as
`Authorization: GOOG1 <access ID>:<base64 signature>`.

Like S3, it sends requests through the `objstore.Transport` service; see [TLS backends](#tls-backends) for how to
provide one. `GcsConfig` carries the same `tls` field as `S3Config` and `AzureConfig`: with the default
`tls: .Blood` provide `objstore.HttpTransport` and an `http.Client` yourself (there is no `awslc.Gcs`
wrapper in `pkg/libs/awslc` yet).

`GcsConfig.from_env()` reads the settings from environment variables:

| Variable | Meaning |
|---|---|
| `GCS_BUCKET` | The bucket. Required |
| `GCS_ACCESS_KEY_ID` or `GOOGLE_ACCESS_KEY_ID` | The HMAC access ID. Required |
| `GCS_SECRET_ACCESS_KEY` or `GOOGLE_SECRET_ACCESS_KEY` | The HMAC secret. Required |
| `GCS_ENDPOINT` or `STORAGE_EMULATOR_HOST` | The address, such as a GCS emulator `http://localhost:4443`. The default is `https://storage.googleapis.com` |
| `GCS_PREFIX` | A folder in the bucket. Keys are then relative to it |

```text
let config = objstore.GcsConfig.from_env()?
provide { <a Transport transport>, std.sys.Clock.Live, objstore.Gcs(config) } {
    let bytes = objstore.ObjectStore.get("sales/part-0.parquet", 1 << 30)?
}
```

Against a GCS emulator, set `STORAGE_EMULATOR_HOST` (or `GCS_ENDPOINT`) to its address, for example
`http://localhost:4443`.

`list` is List Objects V2 (`?list-type=2&prefix=…`), `get_range` sends a `Range` header, and `put` is a single
PUT — the multipart operations fail, because the XML API's resumable uploads are not implemented. `Create`
mode sends `x-goog-if-generation-match: 0` and maps `412` to `AlreadyExists`. Deleting a missing object
succeeds. HTTPS endpoints go over the configured TLS backend (see [TLS backends](#tls-backends)): Blood's
unaudited TLS by default, **not for production** until it is audited or replaced.

## Reading many ranges

A remote request is slow to start, so do not send one per small read. `get_ranges` takes all ranges you need
from one object, merges those that lie close together, and reads ahead:

```text
let limiter = objstore.RangeLimiter.new(objstore.REMOTE_IN_FLIGHT)
let parts = objstore.get_ranges("fact.parquet", [(0, 4096), (1048576, 512)], objstore.RangeOptions.remote(), limiter)?
```

Use one limiter per store: it limits how many requests run at the same time.

## Parquet files

`plasma.formats.remote.ParquetFile` (`pkg/formats/remote`) reads a Parquet file from any backend and requests
only the bytes it needs:

```text
let limiter = objstore.RangeLimiter.new(objstore.REMOTE_IN_FLIGHT)
let file = plasma.formats.remote.ParquetFile.open("fact.parquet", limiter)?
let options = plasma.formats.parquet.ReadOptions { columns: .Some(["price"]) }
for g in 0..file.metadata().row_groups.len() {
    let batches = file.read_group(g, options, limiter)?
}
```

- `open` asks for the size, the first 4 bytes and the last 64 KiB of the file. It sends another request if the
  footer or the page indexes are longer than that.
- `read_group` reads the selected columns of one row group. It sends no request if the statistics show that no
  row meets `options.condition`.

Do not replace the file while you read it: Plasma does not check that all requests see the same version.
