"""Offline Edge integration fixture; NOT a live company-data test."""
from pathlib import Path
import pytest
from config import Settings
from knowledge_engine.security import ScopePolicy
from knowledge_engine.browser import NotionBrowserConnector


@pytest.mark.skipif(not Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe').exists(),reason='Installed Edge required')
def test_actual_edge_dom_record_ids_are_discovered(monkeypatch):
    from playwright.sync_api import sync_playwright
    database='12345678-1234-1234-1234-1234567890ab'
    record='abcdefab-1234-1234-1234-1234567890ab'
    url='https://fixture.notion.site/'+database.replace('-','')
    html=f'''<html><head><title>Offline database fixture</title></head><body>
    <div class="notion-frame"><div class="notion-collection_view_page-block" data-block-id="{database}">Database</div>
    <div class="notion-page-block notion-collection-item" data-block-id="{record}">
    <div class="notion-table-view-cell">A real DOM row identifier is evidence for discovery. This fixture only checks DOM extraction and never contacts Notion.</div>
    </div></div></body></html>'''
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        connector=NotionBrowserConnector(Settings(),ScopePolicy(url))
        connector.page=page;connector.allowed_hosts={'fixture.notion.site':'8.8.8.8'}
        monkeypatch.setattr(connector,'_start',lambda u:None)
        monkeypatch.setattr(page,'goto',lambda *args,**kwargs:page.set_content(html))
        try:
            doc=connector.fetch(url)
            assert doc.metadata['record_count']==1
            assert 'https://fixture.notion.site/'+record.replace('-','') in doc.outgoing_links
            assert doc.document_type=='database'
            assert doc.processing_status=='PARTIAL'
        finally:browser.close()
