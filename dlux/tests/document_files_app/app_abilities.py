from dlux.client_api import Ability

ABILITIES = [
    Ability('papers_read', permissions=['document_files_app.view_paper']),
    Ability('papers_write', permissions=['document_files_app.add_paper', 'document_files_app.change_paper'], writes=True),
    Ability('own_notes', permissions=[]),
]
