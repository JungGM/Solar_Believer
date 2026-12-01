from datetime import date

from scripts.repair_generation_gaps import DAY_MASK, build_plan, months_before, preserve_existing, resumable_pages
from scripts.collect_public_history import APIError


def test_excluded_resources_and_pre_first_delivery_are_not_requested():
    today = date(2026,11,27)
    registry = [('koen','active','solar',True),('koen','old','old',True),
                ('iwest','fuel','fuel cell',False)]
    daily = [('koen','active',date(2026,11,24),DAY_MASK,True),
             ('koen','active',date(2026,11,26),DAY_MASK,True),
             ('koen','old',date(2026,6,30),DAY_MASK,True),
             ('iwest','fuel',date(2026,11,26),DAY_MASK,True)]
    plan = build_plan(registry,daily,today)
    assert [(g['resource'],g['day']) for g in plan['gaps']] == [('active','2026-11-25')]
    assert len(plan['excluded']) == 2


def test_daytime_missing_and_night_policy_do_not_confuse_zero_with_missing():
    day = date(2026,11,26)
    registry = [('kospo','a','solar',True),('kospo','b','solar',True)]
    # Masks come from numeric presence, so numeric zero sets its bit as usual.
    daily = [('kospo','a',day,DAY_MASK,True),
             ('kospo','b',day,DAY_MASK & ~(1<<12),True)]
    plan = build_plan(registry,daily,date(2026,11,27))
    assert len(plan['gaps']) == 1
    assert plan['gaps'][0]['missing_hours'] == [12]
    assert months_before(date(2026,5,31),3) == date(2026,2,28)


def test_retry_cannot_erase_existing_zero_or_replace_existing_measurement():
    result = preserve_existing({'q01':None,'q02':99,'q03':8},'komipo',[(0,'0'),(1,'4'),(2,None)])
    assert result == {'q01':'0','q02':'4','q03':8}


def test_quota_resume_does_not_spend_calls_repeating_already_saved_pages():
    class Job:
        def __init__(self,allowed):
            self.allowed = allowed
            self.pages = []

        def request(self,params):
            if len(self.pages)>=self.allowed:
                raise APIError('LOCAL_DAILY_BUDGET','quota')
            page = params['page']
            self.pages.append(page)
            return [{'page':page}],3,{},str(page),{}

    task = {}
    first = Job(1)
    try:
        list(resumable_pages(first,task,{},'page','size',1))
    except APIError:
        pass
    assert first.pages == [1]
    assert task['page_cursor'] == 2
    second = Job(5)
    list(resumable_pages(second,task,{},'page','size',1))
    assert second.pages == [2,3]
