# %%
import os, sys
import numpy as np
import matplotlib.pyplot as plt
sys.path += ['physion/src', 'utils']
import physion
import plot_tools as pt # utils/plot_tools
pt.set_style('dark')

# %%
from physion.analysis.read_NWB import scan_folder_for_NWBfiles
from physion.analysis.read_NWB import Data
from physion.analysis.episodes.build import EpisodeData
dataset = \
    physion.analysis.read_NWB.scan_folder_for_NWBfiles(
        os.path.expanduser('~/DATA/Sally/Npx-WT-2026/'),
        # os.path.expanduser('~/DATA/Sally/NWB_npx_SST_2026/'),
        # for_protocol='bg-luminance',
        for_protocol='Plasticity',
        )
# filenames = [\
#     '2026_08_25-17-52-34',
#     '2026_08_25-19-18-30',
#     '2026_08_26-16-33-01',
#     '2026_08_26-18-51-33',
#     ]
# dataset = physion.analysis.read_NWB.scan_folder_for_NWBfiles(os.path.expanduser('~/DATA/Sally/Npx-WT-2026/'), for_protocol='Plasticity', from_filenames=filenames)

# %%
data = Data(dataset['files'][0])
data.restrict_to_region('VISp')
data.build(['LFP', 'spikes', 'running', 'pupil', 'gaze'])
data.build_MUA(smoothing=10e-3)
# data.build_pLFP(smoothing=5e-3)
# settings['pLFP'] = dict(default_options['pLFP'])  # from physion.dataviz.raw

# %%
from physion.dataviz.raw import plot,\
      find_default_plot_settings, default_options
settings = find_default_plot_settings(data, 
            [
             'running', 'pupil', 
            #  'gaze',
            #  'pLFP', 
             'MUA', 
             'spikes', 
             'rate',
             'LFP', 
             'visual_stim',
            #  'opto',
              ],)
settings["spectrogram"] = {
            "key": "LFP",
            # "normalization": "per-freq",
            # "channels":np.arange(10), # default to None = all channels 
            "freqs": np.linspace(0.1, 20, 30),
            "smoothing": 2,
}
settings['visual_stim']['alpha'] = 0.05
TLIMS = [[55,61], [155,161], [498,504]]

settings['intervals'] = {
    'tlims': TLIMS,
    'labels': ['high', 'mid', 'low'],
    'colors': 'tab:orange',
    'alphas': 0.1,
}
fig1, ax = plot(data, [0, 580], settings=settings, Tbar=60,
    #  fig_args={'ax_scale':(1.9, 5), 'dpi':150})
     fig_args={'ax_scale':(3, 10)})
# datafile label
ax.annotate(data.filename, (1., 1.1), xycoords='axes fraction',
            ha='right', va='bottom', fontsize=7)
# %%
settings['intervals'] = {}


settings = find_default_plot_settings(data, 
            ['running', 'pupil', 'MUA', 
             'spikes', 'rate', 'LFP', 
             'visual_stim'], 
             subsampling_factor=1e-2)
settings['rate']['smoothing'] = 1e-2
fig2, AX = plot(data, TLIMS, settings=settings, 
     fig_args={'ax_scale':(3, 10)},
     Tbar=1)
# time labels of the windows
for ax, tlim in zip(AX, TLIMS):
    ax.annotate('%.0f-%.0fs' % tuple(tlim), (0.5, 1.02), xycoords='axes fraction',
                ha='center', va='bottom', fontsize=7)

# %%
# figures for the lab notes (daily note)
folder = os.path.expanduser('~/Documents/Notebook/Projects/TC-Dyn-Wakefulness/data-analysis')
os.makedirs(folder, exist_ok=True)
name = data.filename.replace('.nwb', '')
fig1.savefig(os.path.join(folder, 'state-charact-%s-full.png' % name), dpi=150, bbox_inches='tight')
fig2.savefig(os.path.join(folder, 'state-charact-%s-windows.png' % name), dpi=150, bbox_inches='tight')
# %%

for f in dataset['files']:
    data = Data(f)
    data.restrict_to_region('VISp')
    data.build(['LFP', 'spikes', 'running', 'pupil', 'gaze'])
    data.build_MUA(smoothing=10e-3)
    settings = find_default_plot_settings(data, 
                ['running', 'pupil', 'MUA', 
                 'spikes', 'rate', 'LFP', 
                 ])
    settings["spectrogram"] = {
                "key": "LFP",
                "freqs": np.linspace(0.1, 20, 30),
                "smoothing": 2,
    }
    fig, ax = plot(data, data.tlim,
                   settings=settings, 
         fig_args={'ax_scale':(3, 10)},
         Tbar=60)
    # datafile label
    ax.annotate(data.filename, (1., 1.1), xycoords='axes fraction',
                ha='right', va='bottom', fontsize=7)
    # for the lab notes (daily note)
    name = data.filename.replace('.nwb', '')
    fig.savefig(os.path.join(folder, 'state-charact-%s-overview.png' % name), dpi=150, bbox_inches='tight')

# %%

