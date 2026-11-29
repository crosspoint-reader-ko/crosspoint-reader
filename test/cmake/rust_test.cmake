include_guard(GLOBAL)
if(CMAKE_GENERATOR MATCHES "Ninja")
  set_property(GLOBAL APPEND PROPERTY JOB_POOLS xp_fixture_cargo=1)
endif()

# Cargo owns source/dependency invalidation; the target directory shares unchanged
# dependencies across these private test crates. CTest still runs the assertions.
function(xp_rust_test name manifest)
  cmake_parse_arguments(RUST "DOCS" "FILTER;WORKING_DIRECTORY;CARGO" "ARGS" ${ARGN})
  find_package(Python3 REQUIRED COMPONENTS Interpreter)
  if(NOT RUST_CARGO)
    find_program(XP_TEST_CARGO cargo REQUIRED)
    set(RUST_CARGO "${XP_TEST_CARGO}")
  endif()
  if(NOT RUST_WORKING_DIRECTORY)
    set(RUST_WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}")
  endif()
  set(driver "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/rust_test.py")
  set(receipt "${CMAKE_CURRENT_BINARY_DIR}/${name}-artifacts.json")
  set(doc_flag)
  if(RUST_DOCS)
    set(doc_flag --docs)
  endif()
  set(pool_args)
  if(CMAKE_GENERATOR MATCHES "Ninja")
    set(pool_args JOB_POOL xp_fixture_cargo)
  endif()
  add_custom_target(${name}_artifacts ALL
    COMMAND ${Python3_EXECUTABLE} "${driver}" prepare "${receipt}" ${doc_flag} --
      ${RUST_CARGO} test --manifest-path "${manifest}"
      --target-dir "${CMAKE_BINARY_DIR}/rust-test-target" ${RUST_ARGS}
    WORKING_DIRECTORY "${RUST_WORKING_DIRECTORY}" BYPRODUCTS "${receipt}" ${pool_args} VERBATIM)
  add_test(NAME ${name} COMMAND ${Python3_EXECUTABLE} "${driver}" run "${receipt}" ${RUST_FILTER})
endfunction()
