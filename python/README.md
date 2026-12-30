# blood-plasma

Python package for [Plasma](https://github.com/frivol-io/plasma), a dataframe and SQL engine
written in Blood. Pre-alpha: not usable yet. Install name `blood-plasma`, import name `plasma`.

CPython 3.11+, including the free-threaded (no-GIL) builds 3.13t and 3.14t: the wheel is
`py3-none-<platform>`, bundles `libplasma` and loads it with `ctypes`, which releases the GIL (if
there is one) during each call, so several Python threads can query at once.
