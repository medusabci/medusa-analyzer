from medusa.core.legacy.recording import Recording as LegacyRecording
from medusa.core.legacy.convert import recorder_recording_to_v2
# from medusa.core import components
from pathlib import Path

files = list(Path(r"X:\MEDUSA Analyzer\Databases\samplegraz_pre_converter_old").rglob("*.bson"))

for idx,file in enumerate(files):
    print(file)
    task = str(file.name).split('.')[0]
    if task not in ['R1', 'R18']:
        continue

    mds_old = LegacyRecording.load(str(file))
    subject = str(file.parent.name)
    mds_new = recorder_recording_to_v2(mds_old)
    mds_new.bids.subject = subject
    mds_new.bids.task = task
    mds_new.save(rf'X:\MEDUSA Analyzer\Databases\samplegraz_pre_converter\sub-{mds_new.bids.subject}_task-{mds_new.bids.task}.h5', data_format='h5')