# `blood bench` micro-benchmark baseline

- Plasma commit: f9762d98afbb83799b8f643ca3866cce9080b7b2
- Machine: Apple M4, 10 cores, 16 GiB memory, macOS-15.7.3-arm64
- Command: `blood bench pkg --save bench/results/micro/baseline-f9762d9` (blood 0.0.29, -O3)
- Benchmarks: 68

| Benchmark | median (ns) | p95 (ns) | instructions | cycles | allocs | heap (MiB) |
|---|---|---|---|---|---|---|
| plasma.formats.csv.bench_read_lineitem_1mb | 2484875 | 3740167 | 33864549 | 8095000 | 351 | 6.1 |
| plasma.formats.csv.bench_write_lineitem_1mb | 2846417 | 3308375 | 44656378 | 9593182 | 184 | 2.7 |
| plasma.formats.parquet.bench_dictionary_strings | 437872 | 767880 | 6423727 | 1142178 | 536 | 1.7 |
| plasma.formats.parquet.bench_dictionary_utf8 | 743698 | 4261557 | 10295044 | 1996231 | 574 | 2.1 |
| plasma.formats.parquet.bench_dictionary_utf8_views | 1172229 | 4542935 | 4781923 | 1685639 | 297 | 1.9 |
| plasma.formats.parquet.bench_filter_rows_selective | 3424818 | 6768234 | 16096676 | 4483455 | 739 | 2.6 |
| plasma.formats.parquet.bench_filter_rows_unselective | 2936542 | 11378312 | 40130012 | 11173918 | 660 | 19.1 |
| plasma.formats.parquet.bench_plain_i64 | 31087 | 38474 | 221801 | 111827 | 169 | 0.5 |
| plasma.formats.parquet.bench_plain_i64_row_groups | 2663604 | 3260208 | 28157863 | 7447640 | 1357 | 4.3 |
| plasma.formats.parquet.bench_plain_i64_with_nulls | 130386 | 149891 | 1765892 | 377201 | 393 | 1.4 |
| plasma.formats.parquet.bench_whole_rows_selective | 2884708 | 3103750 | 40719396 | 10345586 | 613 | 18.8 |
| plasma.formats.parquet.bench_whole_rows_unselective | 2745542 | 2948312 | 37263930 | 8725009 | 613 | 18.8 |
| plasma.formats.parquet.bench_write_distinct_i64 | 1089490 | 1154542 | 7174031 | 3061084 | 108 | 7.5 |
| plasma.formats.parquet.bench_write_repeated_strings | 1305797 | 3985162 | 21698378 | 4631443 | 115 | 3.1 |
| plasma.kernels.bench_add_decimal | 6929 | 7563 | 72407 | 21534 | 1 | 0.1 |
| plasma.kernels.bench_add_f64 | 1533 | 1850 | 16207 | 4486 | 1 | 0.0 |
| plasma.kernels.bench_add_i64 | 1809 | 2240 | 19296 | 4559 | 1 | 0.0 |
| plasma.kernels.bench_cast_f64_to_decimal | 617195 | 719510 | 9300278 | 1786979 | 8192 | 0.3 |
| plasma.kernels.bench_cast_i64_to_i32 | 11851 | 11860 | 197581 | 30999 | 2 | 0.0 |
| plasma.kernels.bench_cast_utf8_to_i64 | 79397 | 89154 | 1413680 | 209178 | 5 | 0.1 |
| plasma.kernels.bench_compare_decimal | 7033 | 10735 | 112032 | 19739 | 1 | 0.0 |
| plasma.kernels.bench_compare_decimal_scales | 21217 | 36368 | 444495 | 65736 | 2 | 0.0 |
| plasma.kernels.bench_compare_i64 | 5337 | 10204 | 114355 | 17531 | 1 | 0.0 |
| plasma.kernels.bench_compare_scalar_f64 | 5962 | 7366 | 102158 | 16469 | 1 | 0.0 |
| plasma.kernels.bench_concat | 95519 | 193632 | 1832682 | 288763 | 18 | 1.0 |
| plasma.kernels.bench_div_decimal | 16773 | 31379 | 351360 | 52262 | 1 | 0.1 |
| plasma.kernels.bench_div_decimal_wide | 114503 | 149212 | 855833 | 301904 | 1 | 0.1 |
| plasma.kernels.bench_filter_i64 | 3128 | 3892 | 56556 | 8966 | 4 | 0.0 |
| plasma.kernels.bench_group_decimal | 45315 | 49325 | 1179007 | 147772 | 1 | 0.0 |
| plasma.kernels.bench_group_i64 | 37601 | 38351 | 467192 | 130945 | 1 | 0.0 |
| plasma.kernels.bench_group_utf8 | 49375 | 57215 | 1388057 | 176541 | 1 | 0.0 |
| plasma.kernels.bench_hash_f64 | 3623 | 5277 | 94298 | 12380 | 0 | 0.0 |
| plasma.kernels.bench_hash_i64 | 2378 | 2505 | 57427 | 8261 | 0 | 0.0 |
| plasma.kernels.bench_hash_utf8 | 8441 | 9907 | 262297 | 28191 | 0 | 0.0 |
| plasma.kernels.bench_ilike_contains | 124005 | 137118 | 2455329 | 457468 | 3 | 0.0 |
| plasma.kernels.bench_ilike_contains_utf8 | 221453 | 232246 | 5159333 | 760173 | 4 | 0.0 |
| plasma.kernels.bench_join_probe_i64 | 8544 | 9320 | 195262 | 30384 | 1 | 0.0 |
| plasma.kernels.bench_length_ascii | 26259 | 29517 | 682498 | 97152 | 2 | 0.0 |
| plasma.kernels.bench_length_utf8 | 42903 | 46164 | 925321 | 153700 | 2 | 0.0 |
| plasma.kernels.bench_like_contains | 50730 | 57955 | 1051443 | 187890 | 2 | 0.0 |
| plasma.kernels.bench_like_exact | 21256 | 25160 | 534570 | 67961 | 2 | 0.0 |
| plasma.kernels.bench_like_general | 143594 | 164279 | 2236837 | 460068 | 2 | 0.0 |
| plasma.kernels.bench_like_general_utf8 | 137230 | 141504 | 2271385 | 522649 | 2 | 0.0 |
| plasma.kernels.bench_like_prefix | 28957 | 30933 | 618229 | 119879 | 2 | 0.0 |
| plasma.kernels.bench_like_suffix | 27472 | 43483 | 598659 | 71685 | 2 | 0.0 |
| plasma.kernels.bench_lower_ascii | 115983 | 141111 | 1781421 | 349989 | 16 | 0.5 |
| plasma.kernels.bench_lower_utf8 | 312344 | 410750 | 5624010 | 821214 | 17 | 0.5 |
| plasma.kernels.bench_mul_decimal | 8563 | 10993 | 102058 | 31968 | 1 | 0.1 |
| plasma.kernels.bench_mul_decimal_wide | 23660 | 26241 | 386645 | 61991 | 2 | 0.1 |
| plasma.kernels.bench_rem_decimal | 19536 | 21722 | 331020 | 71064 | 1 | 0.1 |
| plasma.kernels.bench_sort_decimal | 754391 | 844068 | 8639177 | 1976988 | 19 | 0.3 |
| plasma.kernels.bench_sort_i64 | 486312 | 588706 | 5666169 | 1389144 | 19 | 0.3 |
| plasma.kernels.bench_substring_ascii | 72436 | 100438 | 1322472 | 180370 | 14 | 0.1 |
| plasma.kernels.bench_substring_utf8 | 105924 | 137359 | 1840081 | 249324 | 15 | 0.2 |
| plasma.kernels.bench_sum_decimal_grouped | 12507 | 16384 | 207218 | 29443 | 0 | 0.0 |
| plasma.kernels.bench_sum_i64 | 2376 | 3230 | 28900 | 6214 | 0 | 0.0 |
| plasma.kernels.bench_sum_i64_grouped | 8590 | 10487 | 166274 | 24870 | 0 | 0.0 |
| plasma.kernels.bench_top_10_decimal | 68517 | 79122 | 1124179 | 178426 | 17 | 0.2 |
| plasma.kernels.bench_top_10_i64 | 50339 | 65530 | 841855 | 131258 | 17 | 0.2 |
| plasma.kernels.bench_trim | 98781 | 118475 | 1566409 | 262236 | 15 | 0.3 |
| plasma.optimizer.bench_order_100_greedily | 129368 | 176197 | 1933084 | 379133 | 1809 | 0.6 |
| plasma.optimizer.bench_order_10_joined_inputs | 85656 | 145870 | 1028565 | 219482 | 21 | 0.0 |
| plasma.optimizer.bench_order_12_greedily | 11439 | 11944 | 181700 | 27904 | 182 | 0.0 |
| plasma.optimizer.bench_order_12_joined_inputs | 890547 | 1228906 | 6853956 | 2152806 | 22 | 0.2 |
| plasma.optimizer.bench_order_14_joined_inputs | 6298500 | 6408291 | 49970691 | 16496058 | 22 | 0.6 |
| plasma.optimizer.bench_order_8_joined_inputs | 13282 | 13309 | 167289 | 35025 | 18 | 0.0 |
| plasma.sql.bench_parse | 2863 | 3519 | 41073 | 7304 | 28 | 0.0 |
| plasma.sql.bench_tokenize | 213388 | 231285 | 2597289 | 585384 | 13 | 0.7 |
