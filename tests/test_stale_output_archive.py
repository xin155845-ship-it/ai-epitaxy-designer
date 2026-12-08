def test_archive_is_detached_bounded_and_excludes_credentials(tmp_path):
    from native_app.stale_archive import StaleOutputArchive
    store=StaleOutputArchive(tmp_path,limit=2)
    source={'layers':[{'material':'GaAs'}],'api_key':'private-value','authorization':'Bearer secret'}
    first=store.add('old',source,{'result':[1,2]})
    source['layers'].clear()
    copy=store.read(first);copy['input']['layers'].clear()
    assert store.read(first)['input']['layers']
    assert 'private-value' not in str(store.read(first)) and 'Bearer secret' not in str(store.read(first))
    assert store.read(first)['read_only'] is True
    store.add('two',{},{});store.add('three',{},{});assert len(store.recent())==2
