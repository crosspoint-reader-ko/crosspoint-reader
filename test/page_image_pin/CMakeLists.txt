find_program(PAGE_IMAGE_PIN_CARGO cargo REQUIRED)
include(${CMAKE_CURRENT_SOURCE_DIR}/../cmake/rust_test.cmake)
xp_rust_test(PageImagePin ${CMAKE_CURRENT_SOURCE_DIR}/Cargo.toml
  CARGO ${PAGE_IMAGE_PIN_CARGO} DOCS ARGS --offline --locked)
