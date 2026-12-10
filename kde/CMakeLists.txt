cmake_minimum_required(VERSION 3.21)
project(deskhatch LANGUAGES CXX)

# The KDE front end. The shared core (bin/omaremote-session, native/ with the OMARemote QML module)
# is built and installed on its own; this needs Kirigami and qqc2-desktop-style only at run time.
find_package(Qt6 6.5 REQUIRED COMPONENTS Gui Widgets Quick QuickControls2 Concurrent)
qt_standard_project_setup(REQUIRES 6.5)

qt_add_executable(deskhatch src/main.cpp src/backend.cpp src/backend.h)

# Shared with the Omarchy front end: plain JS, no Quickshell.
set(SHARED_JS ${CMAKE_CURRENT_SOURCE_DIR}/../ui/js/Format.js ${CMAKE_CURRENT_SOURCE_DIR}/../ui/js/Limits.js)
set_source_files_properties(${CMAKE_CURRENT_SOURCE_DIR}/../ui/js/Format.js PROPERTIES QT_RESOURCE_ALIAS qml/js/Format.js)
set_source_files_properties(${CMAKE_CURRENT_SOURCE_DIR}/../ui/js/Limits.js PROPERTIES QT_RESOURCE_ALIAS qml/js/Limits.js)
set_source_files_properties(qml/Store.qml qml/Sessions.qml qml/Secrets.qml qml/Sync.qml PROPERTIES QT_QML_SINGLETON_TYPE TRUE)

qt_add_qml_module(deskhatch
  URI DeskHatch
  VERSION 1.0
  QML_FILES
    qml/Main.qml
    qml/Store.qml
    qml/Sessions.qml
    qml/Secrets.qml
    qml/Sync.qml
    qml/SettingsDialog.qml
    qml/ImportPreview.qml
    qml/PlacesSidebar.qml
    qml/ConnectionList.qml
    qml/Detail.qml
    qml/PinnedList.qml
    qml/SessionTab.qml
    qml/PromptCard.qml
    qml/LogDialog.qml
    qml/Editor.qml
    qml/GroupEditor.qml
    qml/CredentialEditor.qml
    qml/Choice.qml
    qml/QuickConnect.qml
    qml/js/Icons.js
    qml/js/Plain.js
    ${SHARED_JS}
)
# The window icon's fallback, as :/icons/io.github.rfdegroot.DeskHatch.svg.
qt_add_resources(deskhatch icons PREFIX "/icons" BASE data/icons
  FILES data/icons/io.github.rfdegroot.DeskHatch.svg)
target_link_libraries(deskhatch PRIVATE Qt6::Gui Qt6::Widgets Qt6::Quick Qt6::QuickControls2 Qt6::Concurrent)
# The generated type registration includes <backend.h>.
target_include_directories(deskhatch PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/src)
target_compile_options(deskhatch PRIVATE -Wall -Wextra)

include(GNUInstallDirs)
install(TARGETS deskhatch RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES data/io.github.rfdegroot.DeskHatch.desktop DESTINATION ${CMAKE_INSTALL_DATADIR}/applications)
install(FILES data/io.github.rfdegroot.DeskHatch.metainfo.xml DESTINATION ${CMAKE_INSTALL_DATADIR}/metainfo)
install(FILES data/icons/io.github.rfdegroot.DeskHatch.svg DESTINATION ${CMAKE_INSTALL_DATADIR}/icons/hicolor/scalable/apps)
