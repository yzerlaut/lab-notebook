# %%
import os, sys
import numpy as np
sys.path += ['physion/src']
import physion

# %%
from physion.analysis.read_NWB import scan_folder_for_NWBfiles
dataset = \
    physion.analysis.read_NWB.scan_folder_for_NWBfiles(
        os.path.expanduser('~/DATA/Sally/NWB_npx_SST_2026/'),
        for_protocol='bg-luminance')
# filenames = [\
#     '2026_11_24-14-06-15',
#     '2026_11_25-13-21-25',
#     '2026_11_29-15-06-15',
#     '2026_12_01-14-51-23',
#     ]
# dataset = physion.analysis.read_NWB.scan_folder_for_NWBfiles(os.path.expanduser('~/DATA/Sally/NWB_npx_SST_2026/'), for_protocol='bg-luminance', from_filenames=filenames)

# %%
from physion.analysis.read_NWB import Data
from physion.analysis.episodes.build import EpisodeData
modalities = ['LFP', 'spikes', 'MUA']
for i, f in enumerate(dataset['files']):
    data = physion.analysis.read_NWB.Data(f)
    data.build(modalities)
    for p in data.protocols:
        ep = EpisodeData(data, 
                         quantities=modalities,
                         protocol_name=p) 
        ep.save('./temp')

# %%
