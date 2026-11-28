"""Her 15 dk'da canlı iyonosonda + uzay havası anlık görüntüsünü arşivle (geçmiş kayıtları o anki iyonosferle çözmek için)."""
import os as _os; _R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))   # proje kökü
import sys, time, json, os, datetime
sys.path.insert(0, (_R + ''))
from grgn import iono
A = (_R + '/data_iono/archive'); os.makedirs(A, exist_ok=True)
until = datetime.datetime.utcnow() + datetime.timedelta(hours=float(sys.argv[1]) if len(sys.argv) > 1 else 12)
while datetime.datetime.utcnow() < until:
    now = datetime.datetime.utcnow()
    try:
        iono._get('stations', max_age=60); iono._get('kp', max_age=600)
        snap = dict(time=now.isoformat(timespec='seconds'), sondes=iono.sondes(at=now, max_age_h=1.5), space=iono.space_weather())
        json.dump(snap, open(os.path.join(A, now.strftime('%Y%m%dT%H%M') + '.json'), 'w'))
    except Exception as e:
        print('hata', e, flush=True)
    time.sleep(900)
