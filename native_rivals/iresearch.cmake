add_library(indexpier_control SHARED "${BENCH_SOURCE}/iresearch.cpp")
target_compile_options(indexpier_control PRIVATE
    -Wno-missing-template-arg-list-after-template-kw -fvisibility=hidden)
target_include_directories(indexpier_control PRIVATE
    $<TARGET_PROPERTY:iresearch-static,INCLUDE_DIRECTORIES>
    ${IResearch_INCLUDE_DIR} ${Boost_INCLUDE_DIRS})
target_link_libraries(indexpier_control PRIVATE
    iresearch-static ${PTHREAD_LIBRARY} ${ATOMIC_LIBRARY})
set_target_properties(indexpier_control PROPERTIES
    OUTPUT_NAME iresearch PREFIX "" LIBRARY_OUTPUT_DIRECTORY "${BENCH_OUTPUT}")
