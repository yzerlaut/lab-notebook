"""
population of independent LIF neurons (snd) reproducing the temporal firing
pattern of `drawing-firing.svg`, with rates divided by 10 (RATE_FACTOR) and
the baseline lowered by 30% (BASELINE_FACTOR): baseline (~0.16Hz),
stimulus-evoked transients every ~5.8s (sharp rise, 300ms exponential decay)
and a high-rate state (16-33s), back to baseline after

no recurrent connections, each neuron receives three independent Poisson drives:
    - AffExc  : excitatory, time-varying ("modulation" of the state)
    - AffStim : excitatory, time-varying (stimulus-evoked transients only)
    - AffInh  : inhibitory, constant
sparse inputs: ~60-100Hz of excitatory events (6nS), 300Hz of inhibitory events (6nS)

plus four interneurons (single neurons, same LIF model, own excitatory drive
+ the same inhibitory drive), with `mod` the modulation normalized to [0,1]
(baselines x BASELINE_FACTOR):
    - PV  : 2Hz + 5Hz*mod
    - SST : 2Hz, constant
    - VIP : 0.1Hz + 2.9Hz*min(mod/0.4, 1) (3Hz over the whole middle event)
    - NDNF: as VIP

the excitatory drive is obtained by inverting the stationary transfer function
(total excitatory input rate -> output rate) of the neurons:
    AffExc  <- target without the evoked transients
    AffStim <- full target - AffExc

    SND=../utils/spiking_network_dynamics/.venv/bin/python   # brian2 env

    $SND model_spontaneous_with_stim.py transfer  # transfer function -> data/transfer.npz
    $SND model_spontaneous_with_stim.py run       # simulation -> data/model.npz
    python model_spontaneous_with_stim.py plot    # physion env -> model_spontaneous_with_stim.svg
"""
import os, sys
import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(here, 'data'), exist_ok=True)

dt = 1e-4          # s, simulation step
t_warmup = 1.      # s, discarded
tstop = 48.4       # s, duration of the drawing

# target firing rate, (time (s), rate (Hz)) read off drawing-firing.svg
RATE_FACTOR = 0.1
DRAWING = np.array([
    [0.00, 2.25], [0.89, 2.25], [1.03, 5.30], [1.10, 2.28],
    [6.84, 2.27], [6.94, 7.26], [7.07, 2.27],
    [12.59, 2.26], [12.73, 7.36], [12.86, 2.26],
    [15.60, 2.25], [17.26, 4.16], [18.41, 4.16], [18.57, 10.72], [18.78, 4.16],
    [19.70, 4.16], [20.97, 3.07],
    [24.17, 3.04], [24.27, 9.39], [24.55, 3.03],
    [29.85, 2.97], [29.93, 8.29], [30.28, 2.96],
    [32.87, 2.93], [33.75, 1.64],
    [35.88, 1.64], [35.94, 4.89], [36.32, 1.64],
    [41.62, 1.64], [41.69, 6.30], [41.90, 1.64],
    [47.43, 1.64], [47.53, 6.59], [47.71, 1.64], [48.40, 1.64]])
# stimulus-evoked points: peaks above both neighbours by more than 1Hz (in the drawing)
r = DRAWING[:,1]
EVOKED = np.concatenate([[False], (r[1:-1]>r[:-2]+1) & (r[1:-1]>r[2:]+1), [False]])
# sharper evoked transients: rise and decay shortened by SHARPEN around the peak
SHARPEN = 0.5
# stronger evoked transients: amplitude above the local baseline multiplied by EVOKED_GAIN
EVOKED_GAIN = 0.84
# same baseline before and after the middle event: the low-rate state (>33.75s)
# is shifted up to the initial baseline level (evoked amplitudes preserved)
DRAWING[DRAWING[:,0]>=33.75, 1] += DRAWING[0,1]-DRAWING[-1,1]
TARGET = DRAWING*[1, RATE_FACTOR]
# per-stimulus amplitude factor (4th stimulus halved)
EVOKED_SCALE = np.ones(np.sum(EVOKED))
EVOKED_SCALE[3] = 0.5
for i, k in enumerate(np.flatnonzero(EVOKED)):
    TARGET[[k-1, k+1], 0] = TARGET[k, 0]+SHARPEN*(TARGET[[k-1, k+1], 0]-TARGET[k, 0])
    base = TARGET[[k-1, k+1], 1].mean()
    TARGET[k, 1] = base+EVOKED_GAIN*EVOKED_SCALE[i]*(TARGET[k, 1]-base)
# baseline firing lowered by 30% (all neurons), deflections preserved
BASELINE_FACTOR = 0.7
TARGET[:, 1] -= (1-BASELINE_FACTOR)*TARGET[0, 1]
# evoked transients: linear rise to the peak, then exponential decay
EVOKED_DECAY = 0.3   # s


def evoked_target(t):
    """ sum of the evoked transients (above the state target) at times t (s) """
    out = 0*t
    for k in np.flatnonzero(EVOKED):
        t_rise, t_peak = TARGET[k-1, 0], TARGET[k, 0]
        amp = TARGET[k, 1]-TARGET[[k-1, k+1], 1].mean()
        rise = (t>=t_rise) & (t<t_peak)
        out[rise] += amp*(t[rise]-t_rise)/(t_peak-t_rise)
        decay = t>=t_peak
        out[decay] += amp*np.exp(-(t[decay]-t_peak)/EVOKED_DECAY)
    return out

# stimulus onsets (s): 100ms before the rise of each evoked transient
STIM_ONSETS = TARGET[np.flatnonzero(EVOKED)-1, 0]-0.1

N_cells = 4000
# afferent synapses per neuron, weights, inhibitory rate (per synapse)
N_exc, N_stim, N_inh = 10, 10, 10
w_exc, w_inh = 6, 6        # nS
rate_inh = 30.             # Hz

# interneurons: target rate = base + amp*min(mod/sat, 1),
#   mod: modulation normalized to [0,1] (the middle plateau is at ~0.45)
INTERNEURONS = {'PV': dict(base=2., amp=5., sat=1., color='tab:red'),
                'SST': dict(base=2., amp=0., sat=1., color='tab:orange'),
                'VIP': dict(base=0.1, amp=2.9, sat=0.4, color='tab:purple'),
                'NDNF': dict(base=0.1, amp=2.9, sat=0.4, color='#f2af0d')}


def model(exc_rate, stim_rate, tstop, record_Vm=True, inter_rates={}):
    """
    snd model description, `exc_rate`, `stim_rate`: total excitatory input
    rates per neuron (Hz), constants or arrays sampled every dt
    `inter_rates`: {name: total excitatory input rate} of the interneurons
    """
    from brian2 import ms, mV, nS, pF, Hz, second
    LIF = dict(gL=10*nS, C=200*pF, tref=5*ms, EL=-70*mV, Vr=-70*mV, VT=-50*mV)
    record = {'Cells': dict(spikes=True)}
    if record_Vm:
        record['Cells'].update(variables=['V'], record=5, dt=0.5*ms)
    M = {
        'dt': dt*second, 'tstop': tstop*second, 'seed': 3,
        'channels': {'AMPA': dict(kind='exp', E=0*mV, tau=5*ms),
                     'GABA': dict(kind='exp', E=-80*mV, tau=5*ms)},
        'populations': {'Cells': dict(N=N_cells, kind='LIF', params=LIF)},
        'afferents': {'AffExc': dict(N=N_exc, rate=np.asarray(exc_rate)/N_exc*Hz),
                      'AffStim': dict(N=N_stim, rate=np.asarray(stim_rate)/N_stim*Hz),
                      'AffInh': dict(N=N_inh, rate=rate_inh*Hz)},
        'projections': {
            ('AffExc', 'Cells'): dict(channel='AMPA', w=w_exc*nS, indegree=N_exc),
            ('AffStim', 'Cells'): dict(channel='AMPA', w=w_exc*nS, indegree=N_stim),
            ('AffInh', 'Cells'): dict(channel='GABA', w=w_inh*nS, indegree=N_inh)},
        'record': record}
    for name, rate in inter_rates.items():
        M['populations'][name] = dict(N=1, kind='LIF', params=LIF)
        M['afferents']['Aff'+name] = dict(N=N_exc, rate=np.asarray(rate)/N_exc*Hz)
        M['projections'][('Aff'+name, name)] = dict(channel='AMPA', w=w_exc*nS,
                                                    indegree=N_exc)
        M['projections'][('AffInh', name)] = dict(channel='GABA', w=w_inh*nS,
                                                  indegree=N_inh)
        M['record'][name] = dict(spikes=True, variables=['V'], record=1, dt=0.5*ms)
    return M


def smooth(x, sigma):
    """ gaussian smoothing (sigma in samples), numpy only (no scipy in the brian2 env) """
    k = np.arange(-int(4*sigma), int(4*sigma)+1)
    k = np.exp(-k**2/2/sigma**2)
    xp = np.pad(x, len(k)//2, mode='edge')
    return np.convolve(xp, k/k.sum(), mode='valid')


def import_snd():
    sys.path.insert(0, os.path.join(here, '..', 'utils', 'spiking_network_dynamics'))
    import snd
    return snd


if sys.argv[-1] == 'transfer':
    # stationary output rate for a range of constant total excitatory input rates
    snd = import_snd()
    levels, T, Tdiscard = np.arange(30, 220.1, 2.), 2., 0.2
    rate = np.repeat(levels, int(round(T/dt)))
    _, data = snd.run(model(rate, 0, len(levels)*T, record_Vm=False))
    ts = np.asarray(data['Cells_spikes']['t'])
    out = np.array([np.sum((ts>k*T+Tdiscard) & (ts<(k+1)*T))/(T-Tdiscard)/N_cells
                    for k in range(len(levels))])
    np.savez(os.path.join(here, 'data', 'transfer.npz'), input=levels, output=out)
    print(' '.join('%.0f->%.2f' % x for x in zip(levels, out)))

elif sys.argv[-1] == 'run':
    snd = import_snd()
    # targets, then input rates by inverting the (monotonized) transfer function
    t = np.arange(int(round((t_warmup+tstop)/dt)))*dt
    tf = np.load(os.path.join(here, 'data', 'transfer.npz'))
    out = np.maximum.accumulate(tf['output']) \
        + 1e-6*np.arange(len(tf['output']))   # strictly increasing
    def input_rate(target):
        return np.interp(target, out, tf['input'])
    state_target = smooth(np.interp(t-t_warmup, *TARGET[~EVOKED].T), int(5e-3/dt))
    full_target = state_target+smooth(evoked_target(t-t_warmup), int(5e-3/dt))
    exc_rate = input_rate(state_target)
    stim_rate = np.clip(input_rate(full_target)-exc_rate, 0, None)
    # modulation: excitatory (non-stimulus) input, low-pass filtered (1s)
    sub = 100   # on a 10ms grid
    modulation = smooth(exc_rate[::sub], int(1./dt/sub))

    # interneurons, modulation normalized to [0,1] (baseline: before 10s)
    mod = np.interp(t, np.arange(len(modulation))*sub*dt, modulation)
    mod = mod-np.mean(mod[(t>t_warmup) & (t<t_warmup+10)])
    mod = np.clip(mod/mod.max(), 0, 1)
    inter_rates = {name: input_rate(BASELINE_FACTOR*I['base']+I['amp']*np.clip(mod/I['sat'], 0, 1))
                   for name, I in INTERNEURONS.items()}

    net, data = snd.run(model(exc_rate, stim_rate, t_warmup+tstop,
                              inter_rates=inter_rates), report='text')
    spikes, state = data['Cells_spikes'], data['Cells_state']
    np.savez_compressed(os.path.join(here, 'data', 'model.npz'),
        t_warmup=t_warmup, tstop=tstop, stim_onsets=STIM_ONSETS, target=TARGET, full_target=full_target[::100],
        exc_rate=exc_rate[::sub], stim_rate=stim_rate[::sub],
        modulation=modulation, aff_dt=sub*dt,
        spikes_i=np.asarray(spikes['i']), spikes_t=np.asarray(spikes['t']),
        Vm_t=np.asarray(state['t']), Vm=np.asarray(state['V'])*1e3,
        Vm_neurons=np.asarray(state['record']), N_cells=N_cells,
        **{'%s_%s' % (name, key): np.asarray(val) for name in INTERNEURONS
           for key, val in [('spikes', data['%s_spikes' % name]['t']),
                            ('Vm', np.asarray(data['%s_state' % name]['V'][0])*1e3)]})

elif sys.argv[-1] == 'plot':
    from scipy.ndimage import gaussian_filter1d
    sys.path += [os.path.join(here, '..', 'physion', 'src')]
    import physion.utils.plot_tools as pt

    data = np.load(os.path.join(here, 'data', 'model.npz'))
    t0 = float(data['t_warmup'])
    tlim = [0, float(data['tstop'])]
    dtlim = tlim[1]-tlim[0]
    Tbar, Tbar_label = 2, '2s'
    stim_window, stim_delay, stim_alpha = 0.6, -0.1, 0.07
    color_rate, color_Vm, color_mod = 'dimgrey', 'darkgreen', 'tab:blue'

    # same width as spontaneous_with_stim.py (ax_scale[0]=2.5, one column)
    fig, AX = pt.figure(axes_extents=[[[1,1]], [[1,1]], [[1,9]], [[1,1]]],
                        ax_scale=(2.5,0.7), hspace=0)
    AX = {'spikes':AX[0], 'rate':AX[1], 'Vm':AX[2], 'mod':AX[3]}

    spikes_i, spikes_t = data['spikes_i'], data['spikes_t']-t0
    N_cells = int(data['N_cells'])

    # raster: subset of units
    n_raster = 700
    keep = (spikes_i<n_raster) & (spikes_t>tlim[0]) & (spikes_t<tlim[1])
    AX['spikes'].plot(spikes_t[keep], spikes_i[keep], 'o', ms=0.5,
                      markerfacecolor=color_rate, markeredgecolor='none')
    AX['spikes'].plot(tlim[0]+np.arange(2)*Tbar, 1.12*n_raster+np.zeros(2), 'k-')
    AX['spikes'].annotate(Tbar_label, (tlim[0], 1.18*n_raster))
    AX['spikes'].annotate('%i units' % n_raster, (tlim[0]-0.025*dtlim, 0),
                          ha='right', rotation=90)
    AX['spikes'].set_ylim([-1, 1.18*n_raster])

    # population rate (all neurons), smoothed as the data (50ms)
    bin = 1e-3
    edges = np.arange(tlim[0], tlim[1]+bin, bin)
    fr = gaussian_filter1d(np.histogram(spikes_t, edges)[0]/bin/N_cells,
                           int(50e-3/bin))
    AX['rate'].fill_between(edges[:-1], 0*fr, fr, color=color_rate, lw=0)
    rate = dict(lim=[0,1.3], scale=1, scale_label='1Hz', color=color_rate)

    # membrane potentials, spikes as vertical lines from threshold up to Vpeak
    # (top to bottom: pyramidal cells, then the interneurons)
    # vertical space above a trace: 35mV for the sparse pyramidal spikes,
    # 72mV for the interneurons (their frequent spikes do not cross the next trace)
    traces = [(data['Vm'][k], spikes_t[spikes_i==n], color_Vm, '', 35)
              for k, n in enumerate(data['Vm_neurons'])]
    traces += [(data['%s_Vm' % name], data['%s_spikes' % name]-t0, I['color'], name, 72)
               for name, I in INTERNEURONS.items()]
    # Vm subsampled (10ms), each spike as a vertical line from the last
    # subsampled point before it up to Vpeak (connected to the trace)
    Vpeak, shift, Vm_sub, Vm_lw = 0, 0, 20, 0.1
    Vt = data['Vm_t']-t0
    cond = (Vt>tlim[0]) & (Vt<tlim[1])
    for V, tsp, color, label, space in traces[::-1]:
        tV, sV = Vt[cond][::Vm_sub], V[cond][::Vm_sub]+shift
        AX['Vm'].plot(tV, sV, lw=Vm_lw, color=color)
        tsp = tsp[(tsp>tV[0]) & (tsp<tlim[1])]
        idx = np.searchsorted(tV, tsp)-1
        AX['Vm'].plot(np.repeat(tV[idx], 3),
                      np.column_stack([sV[idx], Vpeak+shift+0*idx,
                                       np.nan*idx]).flatten(),
                      lw=Vm_lw, color=color)
        if label:
            AX['Vm'].annotate(label, (tlim[1], -60+shift), color=color,
                              ha='left', va='center')
        shift += space
    Vm = dict(lim=[-72, Vpeak+shift-space+1],
              scale=20, scale_label='20mV', color=color_Vm)

    # modulation: excitatory (non-stimulus) input rate, low-passed (1s)
    tm = np.arange(len(data['modulation']))*float(data['aff_dt'])-t0
    cond = (tm>tlim[0]) & (tm<tlim[1])
    # baseline level removed (input before the middle event)
    m = data['modulation'][cond]
    m = m-np.mean(m[tm[cond]<10])
    mod = dict(lim=[-0.05*m.max(), 1.05*m.max()],
               scale=5, scale_label='5Hz', color=color_mod)
    AX['mod'].fill_between(tm[cond], 0*m, m, color=color_mod, lw=0)
    AX['mod'].annotate('modulation', (tlim[1], mod['lim'][0]),
                       color=color_mod, ha='right', va='top')

    # y-limits & scale bars
    for key, settings in zip(['rate', 'Vm', 'mod'], [rate, Vm, mod]):
        AX[key].set_ylim(settings['lim'])
        y0 = settings['lim'][0]+.5*np.diff(settings['lim'])[0]
        AX[key].plot((tlim[0]-0.025*dtlim)*np.ones(2),
                     y0-settings['scale']*np.arange(2), color=settings['color'])
        AX[key].annotate(settings['scale_label'], (tlim[0]-0.025*dtlim, y0),
                         color=settings['color'], va='center', ha='right', rotation=90)

    # stimulus windows
    for key in AX:
        ylim = AX[key].get_ylim()
        for t1 in data['stim_onsets']+stim_delay:
            AX[key].fill_between([t1, t1+stim_window],
                                 ylim[0]*np.ones(2), ylim[1]*np.ones(2),
                                 color='k', lw=0, alpha=stim_alpha)
        AX[key].set_ylim(ylim)
        AX[key].axis('off')
        AX[key].set_xlim([tlim[0]-0.05*dtlim, tlim[1]])

    fig.savefig(os.path.join(here, 'model_spontaneous_with_stim.svg'))

else:
    print(__doc__)
