# Golden files

Expected output that is easier to review as a file than inside a test, such as `EXPLAIN` text. Blood
tests compare it byte for byte with the [`golden`](../../pkg/libs/golden) package, as part of `blood test`.

## Update files

```sh
just golden-update                  # all files
just golden-update pkg/exec/explain # the files of one package
```

This rewrites the files that differ and lists them. Read `git diff tests/golden` and commit only what you
meant to change. Without this command nothing is ever written: `blood test` shows a diff and fails, also for
a file that does not exist yet. In CI, where `CI` is set, an update is refused.

## Add files

Add `Dep { name: "golden" }` to the `test_deps` of the package, and `.Env`, `.Fs` and `.Process` to its
`test_caps`. Then compare one output with one file:

```blood
test "the summary is as reviewed" {
    provide { std.sys.Host } { golden.check("csv/summary.txt", summary()) }
}
```

For many cases, put each input in a file and let one test check the folder:

```blood
test "plans are as reviewed" {
    provide { std.sys.Host } { golden.check_folder("explain", ".sql", { sql => explained(sql) }) }
}
```

`explain/join.sql` is then the input for `explain/join.txt`. To add a case, write the input and run
`just golden-update`. A `.txt` file without an input fails the test.

Each output file must belong to one test only.

## Mask unstable values

Output must be the same on every run and machine. Mask what is not, before comparing:

| Function | Effect |
|---|---|
| `golden.mask_times(text)` | `12.3 ms` becomes `<time>` |
| `golden.mask_after(text, "memory ", "size")` | `memory 4096` becomes `memory <size>` |
| `golden.mask_value(text, folder, "folder")` | `/tmp/x1/a.csv` becomes `<folder>/a.csv` |

`mask_times` also changes times that are part of the query, such as `'5 s'`.
