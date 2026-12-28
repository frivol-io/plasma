extern uint32_t plasma_abi_version(void);
extern void plasma_arrow_release_array(uint64_t array);
extern void plasma_arrow_release_schema(uint64_t schema);
extern uint64_t plasma_arrow_roundtrip(uint64_t in_schema, uint64_t in_array, uint64_t out_schema, uint64_t out_array, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
extern uint64_t plasma_sql(const uint8_t *request_ptr, size_t request_len, const uint64_t *schemas_ptr, size_t schemas_len, const uint64_t *arrays_ptr, size_t arrays_len, uint64_t out_schema, uint64_t out_array, uint64_t release_schema, uint64_t release_array, uint8_t *error_ptr, size_t error_len);
