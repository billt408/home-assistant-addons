"""
A simple NiceGUI skeleton application demonstrating a header with a menu button,
a toolbar, central widget area (placeholder for video playback), and a status bar.
"""

from nicegui import ui


class MainWindow:
    def __init__(self) -> None:
        self.setup_header_with_menu()
        self.setup_tool_bar()
        self.setup_central_widget()
        self.setup_status_bar()

    def setup_header_with_menu(self) -> None:
        # Header with a menu button that opens a dropdown menu.
        with ui.header().classes('items-center justify-between'):
            ui.label('My GUI App')
            # Button that triggers the menu
            with ui.button(icon='menu'):
                with ui.menu() as menu:
                    ui.menu_item('File', on_click=lambda: ui.notify('File menu clicked'))
                    ui.menu_item('Help', on_click=lambda: ui.notify('Help menu clicked'))

    def setup_tool_bar(self) -> None:
        # Toolbar with 'Open' and 'Play' actions.
        with ui.row().classes('q-pa-md'):
            ui.button('Open', on_click=lambda: ui.notify('Open action')).props('icon=folder_open')
            ui.button('Play', on_click=lambda: ui.notify('Play action')).props('icon=play_arrow')

    def setup_central_widget(self) -> None:
        # Central widget area (placeholder for video playback).
        with ui.column().classes('items-center q-pa-xl'):
            ui.label('Video Player Placeholder').classes('text-h5')
            # TODO: Replace with actual video player component later

    def setup_status_bar(self) -> None:
        # Simple status bar using footer.
        with ui.footer().classes('items-center q-pa-sm'):
            ui.label('Ready')



MainWindow()
ui.run(host='0.0.0.0', port=8124)
