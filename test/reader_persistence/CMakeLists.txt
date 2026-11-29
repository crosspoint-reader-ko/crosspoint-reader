find_package(Python3 REQUIRED COMPONENTS Interpreter)
include(${CMAKE_CURRENT_SOURCE_DIR}/../cmake/rust_test.cmake)
xp_rust_test(reader_persistence_order ${CMAKE_CURRENT_SOURCE_DIR}/Cargo.toml
  DOCS ARGS --offline)
add_test(NAME reader_store_parity
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/run_stores.py
    --build ${CMAKE_CURRENT_BINARY_DIR}/stores --arduinojson ${XP_TEST_ARDUINOJSON_SRC})
