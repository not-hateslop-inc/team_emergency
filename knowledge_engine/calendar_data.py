"""Bounded public iCalendar import and source-derived operating dates."""
from datetime import datetime,timedelta,timezone
import json
import re


def infer_period(documents):
    dates=[]
    for doc in documents:
        if doc.platform not in ('notion','google_sheets','google_docs') or doc.access_status!='FETCHED':continue
        text=doc.normalized_content
        for y,m,d in re.findall(r'(?<!\d)(20\d{2})[-/.년]\s*(\d{1,2})[-/.월]\s*(\d{1,2})(?:일)?',text):
            try:dates.append(datetime(int(y),int(m),int(d),tzinfo=timezone.utc))
            except ValueError:pass
        for value in re.findall(r'(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}',text):
            try:dates.append(datetime.strptime(value,'%B %d, %Y').replace(tzinfo=timezone.utc))
            except ValueError:pass
    if not dates:return None
    start,end=min(dates),max(dates)+timedelta(days=1)
    if (end-start).days>3660:return None
    return start.isoformat(),end.isoformat()


def parse_ical(data,start,end):
    import icalendar
    import recurring_ical_events
    cal=icalendar.Calendar.from_ical(data)
    begin=datetime.fromisoformat(start.replace('Z','+00:00'));finish=datetime.fromisoformat(end.replace('Z','+00:00'))
    if finish<=begin or (finish-begin).days>3660:raise ValueError('Calendar interval must be positive and bounded to ten years or less')
    result=[]
    for event in recurring_ical_events.of(cal).between(begin,finish):
        dt=event['DTSTART'].dt
        row={k.lower():str(event.get(k,'')) for k in ('UID','SUMMARY','DESCRIPTION','LOCATION','URL','STATUS')}
        row['start']=dt.isoformat();row['end']=event['DTEND'].dt.isoformat() if event.get('DTEND') else None
        row['identifiers']=sorted(set(re.findall(r'\bEDU-\d{4}-H[12]-\d{2}\b',row['summary']+' '+row['description'])))
        result.append(row)
        if len(result)>50000:raise ValueError('Calendar occurrence safety bound exceeded')
    return {'title':str(cal.get('X-WR-CALNAME','Public Calendar')),'events':result,
            'source_components':len(cal.walk('VEVENT')),'time_min':start,'time_max':end,'complete_for_interval':True}
