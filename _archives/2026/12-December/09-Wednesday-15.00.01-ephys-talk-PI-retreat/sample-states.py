"""
zooms on three samples of a Neuropixels recording, side by side with the
same axes ranges: spikes, population rate, LFP

    python ephys-talk-PI-retreat/sample-states.py  --> ephys-talk-PI-retreat/sample-states.svg
"""
import os, sys
import numpy as np
from scipy.ndimage import gaussian_filter1d

here = os.path.dirname(os.path.abspath(__file__))
sys.path += [os.path.join(here, '..', 'physion', 'src')]

from physion.analysis.read_NWB import Data
import physion.utils.plot_tools as pt

filename = os.path.join(os.path.expanduser('~'),
        'DATA/Sally/Npx-WT-2026/NWBs/2026_07_29-17-36-41.nwb')
# zooms: (start, duration) in s, same duration for all
ZOOMS = [[406.5, 1.8], [376.6, 1.8], [365.8, 1.8]]
Tbar, Tbar_label = .3, '300ms'
fontsize = 11   # of the annotations (default: 8)

# panel settings
spikes = dict(ms=2, color='dimgrey')
rate = dict(smoothing=15e-3, lim=[0,17], color='dimgrey',
            scale=10, scale_label='10Hz')
LFP = dict(lim=[-2e3,6e3], space=1.5e3, scale=1000, scale_label='1mV',
           electrodes=[8, 12, 16, 20], lw=0.5, color='darkgreen')

# data
data = Data(filename)
data.build_spikes()
data.spikes = data.spikes[25:,:]
data.build_LFP()


def plot(AX, tlim):
    """ one zoom in the column of axes AX, with time bar and scale bars """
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
    AX['spikes'].annotate(Tbar_label, (tlim[0], 1.18*nUnits), fontsize=fontsize)
    spikes['lim'] = [-1, 1.18*nUnits]

    # population rate
    dt = data.t_spikes[1]-data.t_spikes[0]
    fr = gaussian_filter1d(np.sum(data.spikes[:,cond], axis=0)/dt/nUnits,
                           int(rate['smoothing']/dt))
    AX['rate'].fill_between(data.t_spikes[cond], 0*data.t_spikes[cond], fr,
                            color=spikes['color'], lw=0)

    # LFP
    cond = (data.t_LFP>tlim[0]) & (data.t_LFP<tlim[1])
    for e, elec in enumerate(LFP['electrodes']):
        AX['LFP'].plot(data.t_LFP[cond], LFP['space']*e+data.LFP[elec,cond],
                       lw=LFP['lw'], color=LFP['color'])

    # y-limits, scale bars, x-limits
    for key, settings in zip(['spikes', 'rate', 'LFP'],
                             [spikes, rate, LFP]):
        AX[key].set_ylim(settings['lim'])
        if key!='spikes':
            y0 = settings['lim'][0]+.5*np.diff(settings['lim'])[0]
            AX[key].plot((tlim[0]-0.025*dtlim)*np.ones(2),
                         y0-settings['scale']*np.arange(2), color=settings['color'])
            AX[key].annotate(settings['scale_label'], (tlim[0]-0.025*dtlim, y0),
                             color=settings['color'], fontsize=fontsize,
                             va='center', ha='right', rotation=90)
        AX[key].axis('off')
        AX[key].set_xlim([tlim[0]-0.05*dtlim, tlim[1]])


# one column per zoom, same y-limits on each row and same time range (x-limits)
n = len(ZOOMS)
fig, AX = pt.figure(axes_extents=[[[1,2]]*n, [[1,2]]*n, [[1,3]]*n],
                    ax_scale=(1.7,0.49), hspace=0, wspace=0.3, top=2.)
for j, zoom in enumerate(ZOOMS):
    plot({key:AX[i][j] for i, key in enumerate(['spikes', 'rate', 'LFP'])},
         zoom[0]+np.arange(2)*zoom[1])
fig.savefig(os.path.join(here, 'sample-states.svg'))
