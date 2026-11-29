find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(bookmark_target ${CMAKE_CURRENT_BINARY_DIR}/rust-tools)
add_custom_target(bookmark_tools ALL
  COMMAND ${XP_FFI_CARGO} build --offline --locked --manifest-path ${CMAKE_CURRENT_SOURCE_DIR}/rust/Cargo.toml
    --target-dir ${bookmark_target} --features app-test --bin bookmark-codec --bin bookmark-xpath --bin bookmark-progress-logs
  VERBATIM)
include(${CMAKE_CURRENT_SOURCE_DIR}/../cmake/rust_test.cmake)
xp_rust_test(bookmark_codec_unit ${CMAKE_CURRENT_SOURCE_DIR}/rust/Cargo.toml
  ARGS --offline --locked --features app-test --lib)
add_test(NAME bookmark_bytes_codec
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/codec.py
    --binary ${bookmark_target}/debug/bookmark-codec)
add_test(NAME bookmark_bytes_rust
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/run.py
    --build ${CMAKE_CURRENT_BINARY_DIR}/rust-oracle
    --arduinojson ${XP_TEST_ARDUINOJSON_SRC}
    --archive ${XP_FFI_HOST_ARCHIVE}
    --rust-owner --negative-controls)
add_test(NAME bookmark_bytes_oracle
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/run.py
    --build ${CMAKE_CURRENT_BINARY_DIR}/oracle
    --arduinojson ${XP_TEST_ARDUINOJSON_SRC}
    --archive ${XP_FFI_HOST_ARCHIVE}
    --negative-controls)

add_test(NAME bookmark_progress_oracles
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/progress_oracles.py
    --build ${CMAKE_CURRENT_BINARY_DIR}/progress-oracles --bin-dir ${bookmark_target}/debug)
add_test(NAME bookmark_progress_owner
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/progress_owner.py
    --build ${CMAKE_CURRENT_BINARY_DIR}/progress-owner
    --archive ${XP_FFI_HOST_ARCHIVE})
