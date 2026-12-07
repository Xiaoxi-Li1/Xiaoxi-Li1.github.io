"""Browser regressions for local statistics, fallback sources, and mobile restores."""

import argparse
import copy
import json
import threading
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('build', type=Path)
parser.add_argument('--screenshots', type=Path)
parser.add_argument('--engine', choices=['chromium', 'webkit'], default='chromium')
args = parser.parse_args()
feed = json.loads((args.build / 'assets/data/scholar-metrics.json').read_text())
now = datetime.now(timezone.utc)
fresh = copy.deepcopy(feed)
fresh['updated'] = now.isoformat().replace('+00:00', 'Z')
paper_id = 'XDljV4YAAAAJ:hFOr9nPyWt4C'
checks, errors = [], []


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check(name, value):
    checks.append({'name': name, 'passed': bool(value)})


server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, directory=str(args.build)))
threading.Thread(target=server.serve_forever, daemon=True).start()
origin = f'http://127.0.0.1:{server.server_port}'


def sample(citedby=3701, stars=16150, age=0):
    result = copy.deepcopy(fresh)
    result.update(citedby=citedby, github_stars=stars)
    result['updated'] = (now - timedelta(hours=age)).isoformat().replace('+00:00', 'Z')
    return result


try:
    with sync_playwright() as p:
        browser = getattr(p, args.engine).launch(headless=True)

        def scenario(name, responses, expected, expected_requests, mobile=True, screenshot=False, nojs=False, noabort=False, restore=False, paper_count=None):
            context = browser.new_context(**(p.devices['iPhone 13'] if mobile else {'viewport': {'width':1440, 'height':1000}}),
                                          java_script_enabled=not nojs, service_workers='block')
            context.add_init_script(f'window.metricsTestNow={int(now.timestamp() * 1000)}; Date.now=()=>window.metricsTestNow;')
            if noabort:
                context.add_init_script('window.AbortController=undefined;')
            context.add_init_script("""window.metricsFetches=[]; const originalFetch=window.fetch;
              window.fetch=function(url,options){
                if(String(url).includes('scholar-metrics.json') || String(url).includes('gs_data.json'))
                  window.metricsFetches.push({url:String(url),cache:options && options.cache});
                return originalFetch.apply(this,arguments);
              };""")
            requests, pending = [], []

            def route_request(route):
                url = urlsplit(route.request.url)
                key = 'local' if url.path.endswith('/scholar-metrics.json') else 'cdn' if url.hostname == 'cdn.jsdelivr.net' else 'raw' if url.hostname == 'raw.githubusercontent.com' else None
                if key and (key == 'local' or url.path.endswith('/gs_data.json')):
                    requests.append(key)
                    response = responses.get(key)
                    if response == 'hang':
                        pending.append(route)
                    elif response == 'invalid-json':
                        route.fulfill(status=200, content_type='application/json', body='not json')
                    elif response is None:
                        route.abort()
                    else:
                        route.fulfill(status=200, content_type='application/json', body=json.dumps(response))
                elif url.netloc == urlsplit(origin).netloc:
                    route.continue_()
                else:
                    route.abort()

            context.route('**/*', route_request)
            context.route_web_socket('**/*', lambda route: route.close())
            page = context.new_page()
            page.on('pageerror', lambda e: errors.append(name + ': ' + str(e)))
            page.goto(origin, wait_until='domcontentloaded')
            if not nojs:
                page.wait_for_function("() => getComputedStyle(document.querySelector('#main')).opacity==='1'")
                page.wait_for_function('(n)=>window.metricsFetches.length>=n', arg=len(expected_requests))
            if responses.get('local') == 'hang':
                page.wait_for_function("() => window.metricsFetches.length>=2", timeout=6500)
            if not nojs:
                page.wait_for_function('(v)=>[...document.querySelectorAll("[data-profile-value]")].map(n=>n.textContent).join("|")===v', arg='|'.join(expected), timeout=15000)
            page.wait_for_timeout(250)
            check(name+'_values', page.locator('[data-profile-value]').all_text_contents()==expected)
            check(name+'_sources', requests==expected_requests)
            check(name+'_footer', page.locator('.homepage-footer__updated').inner_text()=='Last updated Nov. 2026')
            check(name+'_one_pair', page.locator('.profile-metrics').count()==1 and page.locator('[data-profile-metric]').count()==2)
            if not nojs:
                check(name+'_no_cached_fetch', all(r['cache']=='no-store' for r in page.evaluate('window.metricsFetches')))
                page.evaluate("window.originalMetricNodes=[...document.querySelectorAll('[data-profile-metric]')]")
                button=page.locator('[data-about-language-toggle]')
                button.click()
                check(name+'_chinese_same_metrics', page.locator('#about-zh [data-profile-value]').all_text_contents()==expected and page.evaluate("[...document.querySelectorAll('[data-profile-metric]')].every((n,i)=>n===window.originalMetricNodes[i])"))
                button.click()
                check(name+'_english_same_metrics', page.locator('#about-en [data-profile-value]').all_text_contents()==expected)
                check(name+'_no_overflow', page.evaluate('document.documentElement.scrollWidth<=innerWidth'))
                if paper_count is not None:
                    paper=page.locator(f'[data-scholar-id="{paper_id}"]')
                    metric=paper.locator('xpath=..')
                    check(name+'_paper_count', paper.text_content()==str(paper_count))
                    check(name+'_paper_visibility', (metric.get_attribute('hidden') is not None)==(paper_count<=20))
                    check(name+'_paper_emphasis', ('publication__metric--emphasized' in (metric.get_attribute('class') or ''))==(paper_count>=100))
                if restore:
                    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
                    page.wait_for_timeout(100)
                    check(name+'_restore_throttled', requests==expected_requests)
                    responses['local']=sample(3702,16200)
                    page.evaluate("window.metricsTestNow+=301000; window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
                    page.wait_for_function("document.querySelector('[data-profile-value]').textContent==='3702'")
                    check(name+'_restored_updates', page.locator('[data-profile-value]').all_text_contents()==['3702','16.2k'])
                    responses['local']=sample(3703,16300)
                    page.evaluate("window.metricsTestNow+=301000; document.dispatchEvent(new Event('visibilitychange'))")
                    page.wait_for_function("document.querySelector('[data-profile-value]').textContent==='3703'")
                    check(name+'_foreground_updates', page.locator('[data-profile-value]').all_text_contents()==['3703','16.3k'])
                    responses['local']=sample(3500,14000,age=24)
                    responses['cdn']=None
                    responses['raw']=None
                    page.evaluate("window.metricsTestNow+=301000; document.dispatchEvent(new Event('visibilitychange'))")
                    page.wait_for_function("window.metricsFetches.length>=6")
                    check(name+'_older_refresh_rejected', page.locator('[data-profile-value]').all_text_contents()==['3703','16.3k'])
            if screenshot and args.screenshots:
                args.screenshots.mkdir(parents=True, exist_ok=True)
                page.locator('#about-me').scroll_into_view_if_needed()
                page.screenshot(path=str(args.screenshots / f'{args.engine}-{name}.png'))
                page.locator('#footer').scroll_into_view_if_needed()
                page.screenshot(path=str(args.screenshots / f'{args.engine}-{name}-footer.png'))
            for route in pending:
                try:
                    route.abort()
                except Exception:
                    pass
            context.close()

        actual=[str(feed['citedby']),f"{((feed['github_stars']+50)//100)/10:.1f}k"]
        scenario('mobile_raw_blocked', {'local':fresh}, actual, ['local'], screenshot=True)
        scenario('desktop_raw_blocked', {'local':fresh}, actual, ['local'], mobile=False, screenshot=True)
        scenario('cdn_fallback', {'cdn':sample()}, ['3701','16.2k'], ['local','cdn'])
        scenario('raw_fallback', {'raw':sample()}, ['3701','16.2k'], ['local','cdn','raw'])
        scenario('offline_snapshot', {}, actual, ['local','cdn','raw'])
        scenario('invalid_json', {'local':'invalid-json','cdn':sample()}, ['3701','16.2k'], ['local','cdn'])
        wrong=sample(); wrong['scholar_id']='another-person'
        scenario('wrong_author', {'local':wrong,'cdn':sample()}, ['3701','16.2k'], ['local','cdn'])
        scenario('stale_cdn', {'local':sample(3500,14000,age=96),'cdn':sample(3400,13000,age=144),'raw':sample()}, ['3701','16.2k'], ['local','cdn','raw'])
        scenario('zero_totals', {'local':sample(0,0)}, actual, ['local','cdn','raw'])
        scenario('legitimate_decrease', {'local':sample(3573,15117)}, ['3573','15.1k'], ['local'])
        partial=sample(); partial['github_stars']='not-a-number'
        scenario('partial_failure', {'local':partial}, ['3701',actual[1]], ['local','cdn','raw'])
        future=sample(); future['updated']=(now+timedelta(days=1)).isoformat()
        scenario('future_timestamp', {'local':future}, actual, ['local','cdn','raw'])
        scenario('timeout_fallback', {'local':'hang','cdn':sample()}, ['3701','16.2k'], ['local','cdn'])
        scenario('no_abortcontroller', {'local':fresh}, actual, ['local'], noabort=True)
        scenario('no_javascript', {'local':fresh}, actual, [], nojs=True)
        scenario('mobile_restore', {'local':fresh}, actual, ['local'], restore=True)
        for count in [20,21,99,100]:
            updated_paper=sample()
            updated_paper['publications'][paper_id]={'num_citations':count}
            scenario(f'paper_{count}', {'local':updated_paper}, ['3701','16.2k'], ['local'], paper_count=count)
        browser.close()
finally:
    server.shutdown()
    server.server_close()

check('no_javascript_errors', not errors)
failures=[c for c in checks if not c['passed']]
report={'engine':args.engine,'checks':len(checks),'failures':failures,'javascript_errors':errors}
if args.screenshots:
    (args.screenshots / f'{args.engine}-report.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
raise SystemExit(bool(failures))
