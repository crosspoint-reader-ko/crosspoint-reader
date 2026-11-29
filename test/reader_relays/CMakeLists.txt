include(${CMAKE_CURRENT_SOURCE_DIR}/../cmake/rust_test.cmake)
xp_rust_test(reader_direct_relays ${CMAKE_CURRENT_SOURCE_DIR}/Cargo.toml
  DOCS ARGS --offline)
