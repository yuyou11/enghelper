cmake_minimum_required(VERSION 3.16)

project(enghelperkwin LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Only Qt6::Gui and KF6::WindowSystem are needed: the shim is a thin wrapper
# around KWindowShadow / KWindowShadowTile and nothing else.
find_package(Qt6 6.5 REQUIRED COMPONENTS Gui)

# Prefer the KF6 umbrella package (Debian, Arch, ...).  Fedora ships one
# Config per framework and no umbrella, so fall back to KF6WindowSystem.
find_package(KF6 6.0 QUIET COMPONENTS WindowSystem)
if(NOT TARGET KF6::WindowSystem)
    find_package(KF6WindowSystem 6.0 REQUIRED)
endif()

add_library(enghelperkwin SHARED kwinshadowbridge.cpp)
target_link_libraries(enghelperkwin PRIVATE Qt6::Gui KF6::WindowSystem)
target_compile_definitions(enghelperkwin PRIVATE QT_NO_KEYWORDS)

set_target_properties(enghelperkwin PROPERTIES
    OUTPUT_NAME enghelperkwin
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
)

# Copy the result next to the Python package so ctypes can find it without an
# install step.  `install()` is kept for the RPM packaging path.
add_custom_command(TARGET enghelperkwin POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${CMAKE_CURRENT_SOURCE_DIR}/../enghelper/native"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "$<TARGET_FILE:enghelperkwin>"
            "${CMAKE_CURRENT_SOURCE_DIR}/../enghelper/native/$<TARGET_FILE_NAME:enghelperkwin>"
    COMMENT "Copying libenghelperkwin.so into enghelper/native/"
)

install(TARGETS enghelperkwin LIBRARY DESTINATION lib)
