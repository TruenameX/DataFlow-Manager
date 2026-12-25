"""Loss of an engineering owner during setup, before processing any data."""
if __name__=='__main__':
    import fcntl,json,os,subprocess,sys,uuid
    from stand import Stand,here,check
    os.umask(0o077)
    if len(sys.argv)>1:
        s=Stand(sys.argv[1])
        s.begin()
        s.setup()
        from quota import quota
        with quota(s):
            s.save(injected_owner_exit=True)
            os._exit(23)
    key=uuid.uuid4().hex
    s=Stand(key)
    try:
        result=subprocess.run([sys.executable,'-B',__file__,key],timeout=55)
        check(result.returncode==23,'setup')
        s.log=json.loads(s.path.read_bytes())
        check(s.log['injected_owner_exit'] and s.own('w1'),'worker')
    finally:
        if s.path.exists():
            subprocess.run([sys.executable,'-B',str(here/'run.py'),key],check=True,timeout=60)
    check(json.loads(s.path.read_bytes())['cleanup'] and not s.own('w1'),'independent removal')
    print('independent cleanup PASS')
