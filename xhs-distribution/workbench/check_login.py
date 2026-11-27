"""Explicit login checks always read the current browser, bypassing cached failures."""
import argparse,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'scripts'))
from chrome_launcher import ensure_chrome
from cdp_publish import XiaohongshuPublisher
from run_lock import single_instance
p=argparse.ArgumentParser();p.add_argument('--port',type=int,required=True);p.add_argument('--account',required=True)
a=p.parse_args()
with single_instance('post_to_xhs_publish'):
    if not ensure_chrome(port=a.port,headless=False,account=a.account):sys.exit(2)
    pub=XiaohongshuPublisher(port=a.port,account_name=a.account)
    try:
        pub.connect(reuse_existing_tab=True)
        pub.login_cache_ttl_seconds=0
        result=pub.check_login()
        print('LOGIN_CONFIRMED' if result else 'NOT_LOGGED_IN')
        sys.exit(0 if result else 1)
    finally:pub.disconnect()