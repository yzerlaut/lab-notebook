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
        os.path.expanduser('~/DATA/Sally/NWB_npx_SST_2026/'),
        for_protocol='bg-luminance')
# filenames = [\
#     '2026_08_25-17-52-34',
#     '2026_08_25-19-18-30',
#     '2026_08_26-16-33-01',
#     '2026_08_26-18-51-33',
#     ]
# dataset = physion.analysis.read_NWB.scan_folder_for_NWBfiles(os.path.expanduser('~/DATA/Sally/NWB_npx_SST_2026/'), for_protocol='bg-luminance', from_filenames=filenames)

# %%
from physion.utils.wavelet import my_cwt, Morlet_Wavelet_Decay
from scipy.ndimage import gaussian_filter1d
from physion.ephys.tools import filter as lowpass_filter
from physion.analysis.tools import resample

def get_episode_times(data):
    """
    return the start and stop times of the episodes, per luminance
    """
    times = {}
    backgrounds = data.nwbfile.stimulus['screen-color'].data[:].flatten()
    for bg in np.unique(backgrounds):
        cond = backgrounds==bg
        t0 = data.nwbfile.stimulus['time_start_realigned'].data[:].flatten()[np.where(cond)[0][0]]
        t1 = data.nwbfile.stimulus['time_stop_realigned'].data[:].flatten()[np.where(cond)[0][-1]]
        times[float(bg)] = (t0, t1)
    return times


class LuminanceData:
    """
    one recording of the "bg-luminance" protocols, analyzed at the data level

        self.t: time (s) at "fs" (Hz)
        self.LFP, self.pLFP, self.MUA: (channels, time) float32 arrays
        self.depth_LFP, self.depth_MUA: depth (um) of the channels (0: top channel)
        self.times: {luminance: (t0, t1)} intervals of each luminance
        self.spike_times: list of spike times (s), one array per unit
        self.running: running speed (cm/s) at self.t
        self.pupil: pupil diameter (camera pixels) at self.t
        self.freqs, self.spectra: see compute_spectra

    build from the NWB file:   ld = LuminanceData.from_nwb(nwbfile)
    save / reload quickly:     ld.save(folder) / LuminanceData.load(nwbfile, folder)
    """
    keys = ['LFP', 'pLFP', 'MUA']

    def __init__(self, **attributes):
        self.__dict__.update(attributes)

    @classmethod
    def from_nwb(cls, filename, fs=200., smoothing=5e-3, LFP_cutoff=60.):
        """
        LFP, pLFP and MUA resampled at "fs", without aliasing:
            pLFP and MUA: gaussian smoothing of width "smoothing" (s) before resampling
                (5 ms: ~80% of the amplitude kept at 20 Hz, <1% at 100 Hz)
            LFP: low-pass filtered at "LFP_cutoff" (Hz, 5th order Butterworth,
                forward-backward: no phase shift) before resampling
        """
        data = Data(filename)
        t = data.tlim[0]+np.arange(int((data.tlim[1]-data.tlim[0])*fs))/fs
        pLFP = data.build_pLFP(smoothing=smoothing, specific_time_sampling=t)
        MUA = data.build_MUA(smoothing=smoothing, specific_time_sampling=t)
        data.build_LFP()
        LFP = lowpass_filter(data.LFP, 1./np.median(np.diff(data.t_LFP)),
                             freq=LFP_cutoff, fType='low-pass', order=5, axis=1)
        LFP = np.array([resample(data.t_LFP, x, t) for x in LFP])
        spike_times = [np.array(data.nwbfile.units['spike_times'][u])
                            for u in data.selected_units] if data.has_spikes() else []
        ld = cls(filename=data.filename, fs=fs, t=t,
                   smoothing=smoothing, LFP_cutoff=LFP_cutoff,
                   LFP=LFP.astype(np.float32),
                   pLFP=pLFP.astype(np.float32),
                   MUA=MUA.astype(np.float32),
                   depth_LFP=data.electrode_depths('LFP'),
                   depth_MUA=data.electrode_depths('MUA'),
                   times=get_episode_times(data),
                   spike_times=spike_times,
                   freqs=None, spectra={})
        ld.add_running(data)
        ld.add_pupil(data)
        return ld

    def add_running(self, data):
        """
        self.running: running speed (cm/s, absolute value) resampled at self.t
            (None if not recorded), data: the physion Data object of the NWB file
        """
        self.running = None
        if data.has_running():
            data.build_running()
            self.running = resample(data.t_running, data.running, self.t,
                                    verbose=False).astype(np.float32)

    def add_pupil(self, data):
        """
        self.pupil: pupil diameter (camera pixels) resampled at self.t
            (None if not recorded), data: the physion Data object of the NWB file
        """
        self.pupil = None
        if data.has_pupil():
            data.build_pupil()
            self.pupil = resample(data.t_pupil, data.pupil, self.t,
                                  verbose=False).astype(np.float32)

    # --- save / reload ---

    @staticmethod
    def filepath(filename, folder):
        name = os.path.basename(filename).replace('.nwb', '')
        return os.path.join(folder, '%s-luminance-data.npy' % name)

    def save(self, folder):
        os.makedirs(folder, exist_ok=True)
        np.save(self.filepath(self.filename, folder), self.__dict__)

    @classmethod
    def load(cls, filename, folder):
        """ filename: the NWB file (or its name) """
        return cls(**np.load(cls.filepath(filename, folder), allow_pickle=True).item())

    # --- luminance intervals ---

    @property
    def luminances(self):
        return np.sort(list(self.times.keys()))

    def interval(self, luminance):
        """ boolean mask of self.t within the interval of "luminance" """
        t0, t1 = self.times[luminance]
        return (self.t>=t0) & (self.t<=t1)

    def depth(self, key):
        return self.depth_MUA if key=='MUA' else self.depth_LFP

    # --- wavelet power (modulus of the wavelet transform) ---

    def power(self, key, luminance, freqs, pad=None):
        """
        (freqs, channels, time) wavelet power of self.<key> within the interval
            of "luminance" (time: self.t[self.interval(luminance)])
        computed on the interval extended by "pad" (s) on each side,
            then cropped: no edge effects (data around the interval)
        pad=None: the support of the wavelet at the lowest frequency
            (2.7/f_min s, e.g. 27 s at 0.1 Hz)
        """
        if pad is None:
            pad = Morlet_Wavelet_Decay(np.min(freqs))
        t0, t1 = self.times[luminance]
        extended = (self.t>=t0-pad) & (self.t<=t1+pad)
        crop = self.interval(luminance)[extended]
        X = getattr(self, key)[:, extended]
        output = np.zeros((len(freqs), X.shape[0], crop.sum()), dtype=np.float32)
        for c in range(X.shape[0]):
            output[:,c,:] = np.abs(my_cwt(X[c,:], freqs, 1./self.fs))[:,crop]
        return output

    def compute_spectra(self, 
                        freqs=np.logspace(np.log10(0.1), np.log10(50), 30), 
                        pad=None):
        """
        self.spectra[stat][key][luminance]: (freqs, channels) wavelet power
            over the interval of each luminance (stored, see save):
                stat='mean': its average over time
                stat='p95': its 95th percentile over time
        """
        self.freqs = np.array(freqs)
        self.spectra = {'mean':{key:{} for key in self.keys},
                        'p95':{key:{} for key in self.keys}}
        for key in self.keys:
            for l in self.luminances:
                P = self.power(key, l, freqs, pad=pad)
                self.spectra['mean'][key][l] = P.mean(axis=-1)
                self.spectra['p95'][key][l] = np.percentile(P, 95, axis=-1)


# %%
folder = './temp'
recompute = False

if recompute:
    for f in dataset['files']:
        ld = LuminanceData.from_nwb(f, fs=200, smoothing=5e-3, LFP_cutoff=60.)
        ld.compute_spectra()
        ld.save(folder)

# %%
DATA = {}
for f in dataset['files']:
    ld = LuminanceData.load(f, folder)
    if 'p95' not in ld.spectra:
        # saved before the "p95" spectra -> computes them and updates the file
        ld.compute_spectra(ld.freqs)
        ld.save(folder)
    if not (hasattr(ld, 'running') and hasattr(ld, 'pupil')):
        # saved before the running speed / pupil -> reads them and updates the file
        data = Data(f)
        ld.add_running(data)
        ld.add_pupil(data)
        ld.save(folder)
    DATA[os.path.basename(f)] = ld

# %%
# spectra (wavelet power vs frequency) of the LFP, pLFP and MUA, per luminance
#   one row per datafile, color: luminance
lum_color = lambda l: plt.cm.Greys_r(0.4+0.6*l/0.75) # dark gray -> white

STAT_LABELS = {'mean':'mean', 'p95':'p95'} # p95: 95th percentile over time

def plot_spectra(DATA, stat='mean', relative=False):
    """
    stat: 'mean' or 'p95' (95th percentile) over time of the wavelet power
            (see compute_spectra)
    relative=False: mean over channels
    relative=True: ratio to the dark condition (luminance 0), computed per channel,
                    then mean +/- s.e.m. over channels
    """
    fig, AX = pt.figure(axes=(3, len(DATA)), ax_scale=(1.2,1.), wspace=1.5,
                        hspace=1.2, top=2.5, reshape_axes=False)
    for i, (filename, ld) in enumerate(DATA.items()):
        for k, key in enumerate(ld.keys):
            spectra = ld.spectra[stat][key]
            for l in (ld.luminances[1:] if relative else ld.luminances):
                if relative:
                    R = spectra[l]/spectra[0.]
                    mean, sem = R.mean(axis=1), R.std(axis=1)/np.sqrt(R.shape[1])
                    AX[i][k].fill_between(ld.freqs, mean-sem, mean+sem, lw=0,
                                          alpha=.2, color=lum_color(l))
                else:
                    mean = spectra[l].mean(axis=1)
                AX[i][k].plot(ld.freqs, mean, color=lum_color(l), lw=1.2)
            if relative:
                AX[i][k].axhline(1, color=lum_color(0.), ls=':', lw=1)
            pt.set_plot(AX[i][k], xscale='log',
                        xticks_labels=None if i==len(DATA)-1 else [],
                        xlabel='freq. (Hz)' if i==len(DATA)-1 else '',
                        ylabel='%s %s power%s' % (STAT_LABELS[stat], key,
                                    '\n(rel. to dark)' if relative else ''))
        pt.annotate(AX[i][0], filename.replace('.nwb', ''), (0, 1.08), fontsize=6)
    for j, l in enumerate(ld.luminances):
        pt.annotate(fig, 'lum. %.2f' % l + (' (ref.)' if (relative and l==0) else ''),
                    (0.2+0.17*j, 0.998), va='top', color=lum_color(l))
    return fig, AX

# %%
fig, AX = plot_spectra(DATA, stat='mean')

# %%
fig, AX = plot_spectra(DATA, stat='mean', relative=True)

# %%
fig, AX = plot_spectra(DATA, stat='p95')

# %%
fig, AX = plot_spectra(DATA, stat='p95', relative=True)

# %%
# high-power episodes: LFP, pLFP, MUA and spikes around the times of highest
#   low-frequency power (wavelet envelope in "band" of the channel-averaged "key")

def low_freq_envelope(ld, key='pLFP', band=(2, 5), n_freqs=4):
    """
    {luminance: (t, envelope)}: maximum over the band frequencies of the
        wavelet power, averaged over channels, within each luminance interval
    """
    freqs = np.linspace(band[0], band[1], n_freqs)
    return {l:(ld.t[ld.interval(l)], ld.power(key, l, freqs).max(axis=0).mean(axis=0))
                for l in ld.luminances}

def find_high_power_episodes(ld, n=4, window=4., smoothing=0.5, **envelope_args):
    """
    the "n" times of highest envelope (see low_freq_envelope), separated by
        at least "window" (s) and at least window/2 away from the interval edges

    the envelope is first smoothed by a gaussian of width "smoothing" (s, std)
        (0.5 s: ~1.2 s full width at half maximum): sustained oscillations
        are favored over brief transients
    returns [(time, luminance, smoothed envelope value), ...] (highest first)
    """
    envelopes = low_freq_envelope(ld, **envelope_args)
    t = np.concatenate([envelopes[l][0] for l in ld.luminances])
    env = np.concatenate([gaussian_filter1d(envelopes[l][1], smoothing*ld.fs,
                                            mode='nearest') if smoothing>0 else\
                            envelopes[l][1] for l in ld.luminances])
    lum = np.concatenate([l+0*envelopes[l][0] for l in ld.luminances])
    valid = np.ones(len(t), dtype=bool)
    for l in ld.luminances:
        t0, t1 = ld.times[l]
        valid[(lum==l) & ((t<t0+window/2) | (t>t1-window/2))] = False
    episodes = []
    for _ in range(n):
        i = np.argmax(np.where(valid, env, -np.inf))
        episodes.append((t[i], lum[i], env[i]))
        valid[np.abs(t-t[i])<window] = False
    return episodes

def episode_spectrogram(ld, key, t, window, freqs, pad=None):
    """
    (freqs, time) wavelet power of ld.<key> within [t-window/2, t+window/2],
        averaged over channels (computed per channel: no cancellation between
        channels), padded by the support of the wavelet at the lowest frequency
    """
    if pad is None:
        pad = Morlet_Wavelet_Decay(np.min(freqs))
    extended = np.abs(ld.t-t)<=window/2+pad
    crop = (np.abs(ld.t-t)<=window/2)[extended]
    X = getattr(ld, key)[:, extended]
    return np.mean([np.abs(my_cwt(x, freqs, 1./ld.fs))[:,crop] for x in X], axis=0)

depth_color = lambda x: plt.cm.cool(x) # x: 0 (shallowest) -> 1 (deepest)

def plot_episodes(ld, episodes, window=4., n_traces=4, freqs=np.linspace(1, 20, 20),
                  trace=None, with_spikes=True, title=''):
    """
    one column per episode ([(time, luminance, ...), ...], centered on "time"), rows:
        - pupil diameter
        - running speed
        - [optional] trace=(label, values over ld.t, boolean marks over ld.t), e.g. the NSI
        - for the LFP, the pLFP and the MUA:
            - mean over channels (white) and "n_traces" channels evenly spaced
                in depth (colored by depth, shallowest on top), all z-scored
            - spectrogram in "freqs" (wavelet power, mean over channels)
            - depth x time map (each channel z-scored over the whole recording)
        - [optional, with_spikes] spike raster (one line per unit)
    returns fig, AX, rows ({row name: row of axes})
    """
    rows = ['pupil', 'running']+(['trace'] if trace is not None else [])+\
        ['%s %s' % (key, r) for key in ld.keys for r in ['traces', 'spectrogram', 'depth']]+\
        (['spikes'] if with_spikes else [])
    # figure layout (mm), taller trace panels
    heights = [1.6 if 'traces' in row else 1 for row in rows]
    ax_w, ax_h, wspace, hspace = 26., 12.6, 4., 3.2
    left, right, bottom, top = 23., 6., 10., 6.+2.*len(rows)/4
    W = left+right+len(episodes)*ax_w+(len(episodes)-1)*wspace
    H = bottom+top+sum(heights)*ax_h+(len(rows)-1)*hspace
    fig = plt.figure(figsize=(W/25.4, H/25.4))
    grid = fig.add_gridspec(len(rows), len(episodes), height_ratios=heights,
                            left=left/W, right=1-right/W, bottom=bottom/H, top=1-top/H,
                            wspace=wspace/ax_w, hspace=hspace/(ax_h*np.mean(heights)))
    AX = [[fig.add_subplot(grid[i,j]) for j in range(len(episodes))]
                for i in range(len(rows))]
    R = dict(zip(rows, AX))
    conds = [np.abs(ld.t-e[0])<=window/2 for e in episodes]
    all_conds = np.any(conds, axis=0)
    zscore = lambda X: (X-X.mean(axis=1, keepdims=True))/X.std(axis=1, keepdims=True)

    def set_axis(row, j, ylabel, **args):
        last = (row==rows[-1])
        yticks_labels = args.pop('yticks_labels', None)
        pt.set_plot(R[row][j], xlim=[-window/2, window/2],
                    xticks_labels=None if last else [],
                    xlabel='time from center (s)' if last else '',
                    ylabel=ylabel if j==0 else '',
                    yticks_labels=yticks_labels if j==0 else [], **args)

    def annotate_range(row, s):
        pt.annotate(R[row][-1], s, (1.02, 0.5), va='center', rotation=90, fontsize=6)

    # pupil diameter and running speed
    for row, signal, label in zip(['pupil', 'running'], [ld.pupil, ld.running],
                                  ['pupil\n(pix)', 'speed\n(cm/s)']):
        if signal is not None:
            lim = [signal[all_conds].min(), signal[all_conds].max()]
            if row=='running':
                lim = [0, max(1., 1.05*lim[1])]
        for j, (e, cond) in enumerate(zip(episodes, conds)):
            if signal is not None:
                R[row][j].plot(ld.t[cond]-e[0], signal[cond], color='white', lw=0.8)
                R[row][j].set_ylim(lim)
            set_axis(row, j, label)
    for j, e in enumerate(episodes):
        pt.annotate(R['pupil'][j], 'lum. %.2f, t=%.1fs' % (e[1], e[0]), (0.5, 1.05),
                    ha='center', color=lum_color(e[1]), fontsize=7)

    # optional trace
    if trace is not None:
        label, values, marks = trace
        for j, (e, cond) in enumerate(zip(episodes, conds)):
            R['trace'][j].plot(ld.t[cond]-e[0], values[cond], color='white', lw=0.8)
            if marks is not None:
                m = cond & marks
                R['trace'][j].plot(ld.t[m]-e[0], values[m], 'o', ms=1.5, color='tab:red')
            R['trace'][j].set_ylim([values[all_conds].min(), values[all_conds].max()])
            set_axis('trace', j, label)

    for key, cmap, lim in zip(ld.keys, ['RdBu_r', 'magma', 'magma'],
                              [(-3, 3), (-1, 4), (-1, 4)]):
        depths = ld.depth(key)
        order = np.argsort(depths)
        Z = zscore(getattr(ld, key))[order]
        # mean trace (white, top) and a few traces evenly spaced in depth
        channels = np.linspace(0, len(order)-1, n_traces).astype(int)
        mean_trace = getattr(ld, key).mean(axis=0)
        mean_trace = (mean_trace-mean_trace.mean())/mean_trace.std()
        offsets = -6*np.arange(n_traces+1)
        colors = ['white']+[depth_color(k/max(1, n_traces-1)) for k in range(n_traces)]
        for j, (e, cond) in enumerate(zip(episodes, conds)):
            for x, offset, color in zip([mean_trace]+[Z[c] for c in channels],
                                        offsets, colors):
                R['%s traces' % key][j].plot(ld.t[cond]-e[0], x[cond]+offset,
                                    color=color, lw=0.6 if color=='white' else 0.35)
            R['%s traces' % key][j].set_ylim([offsets[-1]-6, 6])
            set_axis('%s traces' % key, j, '%s (z)\ndepth (um)' % key, yticks=offsets,
                     yticks_labels=['mean']+['%i' % depths[order][c] for c in channels])
        # spectrogram (mean over channels)
        S = [episode_spectrogram(ld, key, e[0], window, freqs) for e in episodes]
        vmin, vmax = np.percentile(np.concatenate([x.flatten() for x in S]), [1, 99])
        for j, spectrogram in enumerate(S):
            R['%s spectrogram' % key][j].imshow(spectrogram, origin='lower', aspect='auto',
                    cmap='viridis', vmin=vmin, vmax=vmax, interpolation='none',
                    extent=(-window/2, window/2, freqs[0], freqs[-1]))
            set_axis('%s spectrogram' % key, j, '%s power\nfreq. (Hz)' % key)
        annotate_range('%s spectrogram' % key, '[%.1f, %.1f]' % (vmin, vmax))
        # depth x time map
        for j, cond in enumerate(conds):
            R['%s depth' % key][j].imshow(Z[:,cond], aspect='auto', cmap=cmap,
                    vmin=lim[0], vmax=lim[1], interpolation='none',
                    extent=(-window/2, window/2, depths.max(), depths.min()))
            set_axis('%s depth' % key, j, '%s (z)\ndepth (um)' % key)
        annotate_range('%s depth' % key, 'z: [%i, %i]' % lim)

    # optional spike raster
    if with_spikes:
        for j, e in enumerate(episodes):
            for u, spikes in enumerate(ld.spike_times):
                st = spikes[np.abs(spikes-e[0])<=window/2]-e[0]
                R['spikes'][j].scatter(st, u+0*st, s=0.05, lw=0, color='lightgrey')
            R['spikes'][j].set_ylim([-1, len(ld.spike_times)])
            set_axis('spikes', j, 'spikes\nunit #')

    pt.annotate(fig, '%s -- %s' % (ld.filename.replace('.nwb', ''), title),
                (0.01, 0.998), va='top')
    return fig, AX, R

# %%
window = 4. # s
key, band = 'MUA', (2, 5) # signal and frequency band (Hz) used to detect the episodes
for filename, ld in DATA.items():
    episodes = find_high_power_episodes(ld, n=4, 
                                        window=window, 
                                        smoothing=0.5,
                                        key=key, band=band)
    fig, AX, rows = plot_episodes(ld, episodes, window=window,
                                  title='highest %s %i-%i Hz power' % (key, *band))

# %%
# Network State Index (NSI) of the channel-averaged MUA (physion.ephys.NSI)
#   NSI<0: rhythmic state (low-frequency oscillations), NSI>0: desynchronized state
#   validated states: NSI stable over +/-Tstate (see validate_NSI)
from physion.ephys.NSI import compute_NSI, validate_NSI

def MUA_NSI(ld, low_freqs=np.linspace(2, 5, 5), p0_percentile=1, alpha=2.87,
            T_sliding_mean=0.5, Tstate=0.2, var_tolerance_threshold=2.):
    """
    NSI over ld.t of the channel-averaged MUA, p0: "p0_percentile" of that signal
        (other arguments: defaults of physion.ephys.NSI)
    returns NSI, validated (boolean arrays over ld.t)
    """
    mua = ld.MUA.mean(axis=0).astype(float)
    p0 = np.percentile(mua, p0_percentile)
    NSI = compute_NSI(mua, ld.fs, p0=p0, low_freqs=low_freqs, alpha=alpha,
                      T_sliding_mean=T_sliding_mean)
    validated = validate_NSI(ld.t, NSI, Tstate=Tstate,
                             var_tolerance_threshold=var_tolerance_threshold)
    return NSI, validated

def rhythmic_periods(ld, NSI, validated, min_duration=1.):
    """
    rhythmic periods: NSI<0 continuously for at least "min_duration" (s),
        with at least one validated time point (see validate_NSI)
    returns the boolean mask over ld.t and the list of periods (i0, i1) (indices)
    """
    negative = np.concatenate([[False], NSI<0, [False]])
    starts = np.flatnonzero(~negative[:-1] & negative[1:])
    stops = np.flatnonzero(negative[:-1] & ~negative[1:])
    periods = [(i0, i1) for i0, i1 in zip(starts, stops)
                if ((i1-i0)/ld.fs>=min_duration) and validated[i0:i1].any()]
    mask = np.zeros(len(ld.t), dtype=bool)
    for i0, i1 in periods:
        mask[i0:i1] = True
    return mask, periods

def find_NSI_episodes(ld, NSI, periods, n=4, window=4.):
    """
    the "n" rhythmic periods (see rhythmic_periods) of most negative mean NSI,
        centered on the period, separated by at least "window" (s) and
        at least window/2 away from the edges of the luminance intervals
    returns [(time, luminance, mean NSI, duration), ...] (most negative first)
    """
    candidates = []
    for i0, i1 in periods:
        tc = (ld.t[i0]+ld.t[i1-1])/2
        for l in ld.luminances:
            t0, t1 = ld.times[l]
            if (tc>=t0+window/2) and (tc<=t1-window/2):
                candidates.append((tc, l, NSI[i0:i1].mean(), (i1-i0)/ld.fs))
    episodes = []
    for episode in sorted(candidates, key=lambda e: e[2]):
        if len(episodes)<n and all(abs(episode[0]-e[0])>=window for e in episodes):
            episodes.append(episode)
    return episodes

min_duration = 1. # s, minimum duration of the rhythmic periods
for ld in DATA.values():
    ld.NSI, ld.NSI_validated = MUA_NSI(ld)
    ld.NSI_rhythmic, ld.NSI_periods = rhythmic_periods(ld, ld.NSI, ld.NSI_validated,
                                                       min_duration=min_duration)

# %%
# classification: fraction of the validated time in rhythmic periods
#   (NSI<0 for at least "min_duration"), per luminance, one line per datafile
fig, ax = pt.figure(ax_scale=(1.5, 1.5), top=2.5)
for i, (filename, ld) in enumerate(DATA.items()):
    fractions = [np.mean(ld.NSI_rhythmic[ld.interval(l) & ld.NSI_validated])
                    for l in ld.luminances]
    ax.plot(ld.luminances, fractions, 'o-', ms=3, color=plt.cm.tab10(i))
    pt.annotate(fig, filename.replace('.nwb', ''), (0.02, 0.998-0.06*i),
                va='top', color=plt.cm.tab10(i), fontsize=6)
pt.set_plot(ax, xticks=ld.luminances, xlabel='screen lum.',
            ylabel='frac. of time rhythmic\n(NSI<0 for >%.0fs)' % min_duration)

# %%
# rhythmic episodes: rhythmic periods of most negative mean NSI (MUA)
window = 4. # s
for filename, ld in DATA.items():
    episodes = find_NSI_episodes(ld, ld.NSI, ld.NSI_periods, n=4, window=window)
    fig, AX, rows = plot_episodes(ld, episodes, window=window,
                    trace=('MUA NSI', ld.NSI, ld.NSI_rhythmic),
                    title='most rhythmic periods (MUA NSI<0 for >%.0fs)' % min_duration)
    for j, e in enumerate(episodes):
        pt.annotate(rows['trace'][j], '%.1fs' % e[3], (1, 0.02), ha='right', fontsize=6,
                    color='tab:red')

# %%
# running: fraction of time with running speed above "running_threshold",
#   per luminance, one line per datafile
running_threshold = 0.1 # cm/s
fig, ax = pt.figure(ax_scale=(1.5, 1.5), top=2.5)
for i, (filename, ld) in enumerate(DATA.items()):
    if ld.running is not None:
        fractions = [np.mean(ld.running[ld.interval(l)]>running_threshold)
                        for l in ld.luminances]
        ax.plot(ld.luminances, fractions, 'o-', ms=3, color=plt.cm.tab10(i))
    pt.annotate(fig, filename.replace('.nwb', ''), (0.02, 0.998-0.06*i),
                va='top', color=plt.cm.tab10(i), fontsize=6)
pt.set_plot(ax, xticks=ld.luminances, xlabel='screen lum.',
            ylabel='frac. of time running\n(speed>%.1fcm/s)' % running_threshold)

# %%
# rhythmic fraction (MUA NSI<0 for >min_duration, see above) using only
#   non-running periods: speed<=running_threshold, at least "margin" (s)
#   away from any running time point
margin = 1. # s

def non_running(ld, threshold=running_threshold, margin=margin):
    """ boolean mask over ld.t: no running within +/-margin """
    running = (ld.running>threshold).astype(float)
    n = int(margin*ld.fs)
    near_running = np.convolve(running, np.ones(2*n+1), mode='same')>0
    return ~near_running

fig, AX = pt.figure(axes=(3,1), ax_scale=(1.3, 1.3), wspace=2., top=2.5)
for i, (filename, ld) in enumerate(DATA.items()):
    still = non_running(ld)
    for ax, cond in zip(AX[:2], [True, still]):
        fractions = [np.mean(ld.NSI_rhythmic[ld.interval(l) & ld.NSI_validated & cond])
                        for l in ld.luminances]
        ax.plot(ld.luminances, fractions, 'o-', ms=3, color=plt.cm.tab10(i))
    AX[2].plot(ld.luminances, [np.sum(ld.interval(l) & still)/ld.fs for l in ld.luminances],
               'o-', ms=3, color=plt.cm.tab10(i))
    pt.annotate(fig, filename.replace('.nwb', ''), (0.02+0.24*i, 0.998),
                va='top', color=plt.cm.tab10(i), fontsize=6)
for ax, title in zip(AX[:2], ['all time', 'non-running']):
    pt.set_plot(ax, xticks=ld.luminances, xlabel='screen lum.', title=title,
                ylabel='frac. of time rhythmic\n(NSI<0 for >%.0fs)' % min_duration)
pt.set_plot(AX[2], xticks=ld.luminances, xlabel='screen lum.',
            ylabel='non-running time (s)', title='data amount')
AX[0].set_ylim(AX[1].get_ylim()) # same scale

# %%
