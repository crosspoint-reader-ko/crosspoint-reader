include(${CMAKE_CURRENT_SOURCE_DIR}/../cmake/rust_test.cmake)
xp_rust_test(runtime_direct_hal ${CMAKE_CURRENT_SOURCE_DIR}/Cargo.toml
  DOCS ARGS --offline)
