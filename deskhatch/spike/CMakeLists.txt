cmake_minimum_required(VERSION 3.21)
project(deskhatch-spike LANGUAGES CXX)

find_package(Qt6 6.5 REQUIRED COMPONENTS Gui Quick)
qt_standard_project_setup(REQUIRES 6.5)

qt_add_executable(deskhatch-spike main.cpp)
qt_add_qml_module(deskhatch-spike
  URI DeskHatchSpike
  VERSION 1.0
  QML_FILES Main.qml
)
target_link_libraries(deskhatch-spike PRIVATE Qt6::Gui Qt6::Quick)
target_compile_options(deskhatch-spike PRIVATE -Wall -Wextra)
install(TARGETS deskhatch-spike RUNTIME DESTINATION bin)
