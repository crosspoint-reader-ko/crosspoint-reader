Configure with `cmake -S test -B build/test -G Ninja -DCMAKE_BUILD_TYPE=Release`.
Run `test/run_host_tests.sh` for the default host suite or `test/run_host_tests.sh full` for every lane.
The entry point accepts a lane name and an optional build directory. Use `mutation` for changes to an owner or its sensitivity harness, `historical` for reference implementations and recorders, and `exhaustive` for corpus and algorithm changes. Run the five-package Rust suite separately as in CI.
