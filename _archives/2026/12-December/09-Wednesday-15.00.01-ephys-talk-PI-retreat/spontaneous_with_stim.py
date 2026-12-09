"""
full view of a Neuropixels recording in VISp:
    spikes, population rate, LFP, running, whisking
    with shaded stimulus windows

    python ephys-talk-PI-retreat/spontaneous_with_stim.py  --> ephys-talk-PI-retreat/spontaneous_with_stim.svg
"""
import os, sys
import numpy as np
from scipy.ndimage import gaussian_filter1d

here = os.path.dirname(os.path.abspath(__file__))
sys.path += [os.path.join(here, '..', 'physion', 'src')]

from physion.analysis.read_NWB import Data
import physion.utils.plot_tools as pt

filename = os.path.join(os.path.expanduser('~'),
        'DATA/Sally/Npx-WT-2026/NWBs/2026_08_18-17-13-08.nwb')
tlim = [420, 470]
subsampling = 20
Tbar, Tbar_label = 2, '2s'
stim_window, stim_delay, stim_alpha = 0.6, 0.1, 0.07

# panel settings
spikes = dict(ms=0.5, color='dimgrey')
rate = dict(smoothing=50e-3, lim=[0,11], color='dimgrey',
            scale=5, scale_label='5hz')
LFP = dict(lim=[-1e3,9e3], space=2.0e3, scale=1000, scale_label='1mV',
           electrodes=[24, 28, 32, 36], lw=0.2, color='darkgreen')
whisk = dict(lim=[0,40], scale=0, scale_label='a.u.', color='tab:purple')
run = dict(lim=[-1,8.5], scale=2, scale_label='2cm/s', color='tab:blue')

# data
data = Data(filename)
data.build_spikes()
for mod in ['facemotion', 'running', 'LFP']:
    getattr(data, 'build_%s' % mod)()
data.time_start = data.nwbfile.stimulus['time_start_realigned'].data[:]
data.restrict_to_region('VISp')

# figure
fig, AX = pt.figure(axes_extents=[[[1,1]] for _ in range(5)],
                    ax_scale=(2.5,0.7), hspace=0)
AX = {'spikes':AX[0], 'rate':AX[1], 'LFP':AX[2], 'run':AX[3], 'whisk':AX[4]}
dtlim = tlim[1]-tlim[0]

# spikes
cond = (data.t_spikes>tlim[0]) & (data.t_spikes<tlim[1])
nUnits = data.spikes.shape[0]
for i in range(nUnits):
    scond = (data.spikes[i,cond]==1)
    AX['spikes'].plot(data.t_spikes[cond][scond], i+data.spikes[i,cond][scond],
        'o', ms=spikes['ms'], fillstyle='full',
        markerfacecolor=spikes['color'], markeredgecolor='none')
AX['spikes'].plot(tlim[0]+np.arange(2)*Tbar, 1.12*nUnits+np.zeros(2), 'k-')
AX['spikes'].annotate(Tbar_label, (tlim[0], 1.18*nUnits))
AX['spikes'].annotate('%i units' % nUnits,
                      (tlim[0]-0.025*dtlim, 0), ha='right', rotation=90)
spikes['lim'] = [-1, 1.18*nUnits]

# population rate
dt = data.t_spikes[1]-data.t_spikes[0]
fr = gaussian_filter1d(np.sum(data.spikes[:,cond], axis=0)/dt/nUnits,
                       int(rate['smoothing']/dt))
AX['rate'].fill_between(data.t_spikes[cond][::subsampling],
        0*data.t_spikes[cond][::subsampling], fr[::subsampling],
        color=spikes['color'], lw=0)

# LFP
cond = (data.t_LFP>tlim[0]) & (data.t_LFP<tlim[1])
for e, elec in enumerate(LFP['electrodes']):
    AX['LFP'].plot(data.t_LFP[cond][::subsampling],
            LFP['space']*e+data.LFP[elec,cond][::subsampling],
            lw=LFP['lw'], color=LFP['color'])

# whisking & running
for key, t, mod, settings in zip(['whisk', 'run'],
        [data.t_facemotion, data.t_running], [data.facemotion, data.running],
        [whisk, run]):
    cond = (t>tlim[0]) & (t<tlim[1]) & (mod<settings['lim'][1])
    AX[key].plot(t[cond], mod[cond], lw=1, color=settings['color'])

# y-limits & scale bars
for key, settings in zip(['spikes', 'rate', 'LFP', 'whisk', 'run'],
                         [spikes, rate, LFP, whisk, run]):
    AX[key].set_ylim(settings['lim'])
    if key!='spikes':
        y0 = settings['lim'][0]+.5*np.diff(settings['lim'])[0]
        AX[key].plot((tlim[0]-0.025*dtlim)*np.ones(2),
                     y0-settings['scale']*np.arange(2), color=settings['color'])
        AX[key].annotate(settings['scale_label'], (tlim[0]-0.025*dtlim, y0),
                         color=settings['color'],
                         va='center', ha='right', rotation=90)

# stimulus windows
onsets = data.time_start+stim_delay
onsets = onsets[(onsets>tlim[0]-stim_window) & (onsets<tlim[1])]
for key in AX:
    ylim = AX[key].get_ylim()
    for t0 in onsets:
        AX[key].fill_between([t0, t0+stim_window],
                             ylim[0]*np.ones(2), ylim[1]*np.ones(2),
                             color='k', lw=0, alpha=stim_alpha)
    AX[key].set_ylim(ylim)
    AX[key].axis('off')
    AX[key].set_xlim([tlim[0]-0.05*dtlim, tlim[1]])

fig.savefig(os.path.join(here, 'spontaneous_with_stim.svg'))
