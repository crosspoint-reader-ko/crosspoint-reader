# Preserve the implicit native target of the standalone Cargo builds. Different
# feature sets need different output directories even at the same profile.
function(xp_reader_archive variant features)
  set(target_dir "${CMAKE_BINARY_DIR}/reader-archives/${variant}")
  set(archive "${target_dir}/release/libxp_ffi.a")
  set(offline)
  if(variant STREQUAL "shipping")
    set(offline --offline)
  endif()
  add_custom_target(xp_reader_archive_${variant} ALL
    COMMAND ${CMAKE_COMMAND} -E env ${ARGN} ${XP_FFI_CARGO} build ${offline} --locked --release --manifest-path ${REPO_ROOT}/rust/Cargo.toml
      --target-dir "${target_dir}" -p xp-ffi --features "${features}"
    WORKING_DIRECTORY ${REPO_ROOT}/rust
    BYPRODUCTS "${archive}" VERBATIM)
  set(XP_READER_ARCHIVE_${variant} "${archive}" PARENT_SCOPE)
endfunction()

xp_reader_archive(app "app-test,sd-font-catalog")
xp_reader_archive(strips "app-test,sd-font-catalog,reader-strips")
xp_reader_archive(catalog_off "app-test")
xp_reader_archive(shipping "chapter-test,sd-font-catalog")
set(XP_READER_SHIPPING_ARGS --archive "${XP_READER_ARCHIVE_shipping}")

xp_reader_archive(i18n_all "sd-font-catalog" XP_I18N_BUILTIN_LANGS=all XP_I18N_STRIP_UNUSED=0)
xp_reader_archive(i18n_en_fr "sd-font-catalog" XP_I18N_BUILTIN_LANGS=EN,FR XP_I18N_STRIP_UNUSED=0)
xp_reader_archive(i18n_stripped "sd-font-catalog" XP_I18N_BUILTIN_LANGS=all XP_I18N_STRIP_UNUSED=1)
