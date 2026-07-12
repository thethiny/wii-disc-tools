cmake_minimum_required(VERSION 3.20)
project(wiitools C)

set(CMAKE_C_STANDARD 11)

add_library(wiitools SHARED
    wbfs.c
    junk.c
    sha1.c
    util.c
)

target_compile_definitions(wiitools PRIVATE WIITOOLS_EXPORTS)

if(MSVC)
    target_compile_options(wiitools PRIVATE /O2 /W3)
endif()

set_target_properties(wiitools PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/../../build"
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/../../build"
)
