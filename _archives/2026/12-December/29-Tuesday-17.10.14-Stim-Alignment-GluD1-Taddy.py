# %% [markdown]
# # Alignment of the visual stimulation: GluD1 KO vs WT (Taddy)
#
# Do visually-evoked responses start where they should relative to the
# stimulus onset? Is that stable over the recording?
#
# Two independent measurements, both computed over consecutive segments of each
# recording (default: four quarters):
#
# 1. **Photodiode** (when it is present): the lag between the stored episode
#    onsets and the monitoring-square onset on the screen.
# 2. **Visually-evoked activity**: the latency of the population response
#    (onset = 20% rise, half-rise = 50% rise of the trial-averaged response).
#
# The stored onsets (`time_start_realigned`, "current timestamps" below) are
# compared with the photodiode realignment that physion does
# (`realign_from_photodiode`, default settings), and a setting is estimated for
# the recordings without a photodiode.
#
# History: the first NWBs were all built with `force_to_visualStimTimestamps`
# (stored onsets = protocol times). Since 2026-12-29 the sessions with a
# photodiode are realigned from it (see the "notes" column and the "Changelog"
# sheet of the DataTable).
#
# Timing of the imaging frames: Prairie's `relativeTime` + a hard-coded
# `TwoP_trigger_delay=0.1` s (physion/src/physion/assembling/add_ophys.py).

# %%
import os, sys, io, contextlib
import numpy as np
from scipy import stats
import matplotlib.pylab as plt

sys.path += ['physion/src']

from physion.analysis.read_NWB import Data
from physion.assembling.realign_from_photodiode import realign_from_photodiode
import physion.utils.plot_tools as pt

pt.set_style('dark')

folder = os.path.join(os.path.expanduser('~'),'DATA','Taddy',
                'PYR_GluD1KO-vs-WT_Tuning-Contrast_2026')

# NWB files in the "NWBs" subfolder (physion's default destination), if present
nwb_folder = os.path.join(folder, 'NWBs') if os.path.isdir(os.path.join(folder, 'NWBs')) else folder
FILES = sorted([f for f in os.listdir(nwb_folder) if f.endswith('.nwb')])

# constant shift of the onsets applied at the NWB build ("stim_onset_shift_ms"
#   column of the DataTable): applied here too to physion's photodiode realignment
import pandas as pd
table = pd.read_excel(os.path.join(folder, 'DataTable.xlsx'), sheet_name='Recordings')
ONSET_SHIFT = {}
if 'stim_onset_shift_ms' in table:
    for day, time, shift in zip(table['day'], table['time'], table['stim_onset_shift_ms']):
        ONSET_SHIFT['%s-%s' % (day, time)] = 0. if pd.isna(shift) else 1e-3*float(shift)
print('%i files in "%s"' % (len(FILES), nwb_folder))

# %% [markdown]
# ## Parameters

# %%
N_SEGMENTS = 4             # recording split in consecutive segments of episodes
MAX_STIM_DURATION = 10.    # (s) longer episodes (10min grey screen) are not stimuli

PD_Z_THRESHOLD = 2.        # photodiode "present" if its evoked z-score is above
PD_WINDOW = [-0.2, 0.6]    # (s) photodiode snippets around the stored onsets
PD_DISAGREEMENT = 0.05     # (s) physion realignment vs local search -> flagged

# windows to select responsive ROIs (broad, to tolerate a misalignment)
PRE, POST = [-1.5, -0.5], [0.5, 2.]
P_RESPONSIVE = 1e-3
MIN_RESPONSIVE = 20        # fewer responsive ROIs -> no latency estimate

# signal of the population response: 'dFoF' or 'Deconvolved'
#   (both are stored: changing it only needs re-running the cells below the analysis)
QUANTITY = 'dFoF'
TAU_DECONVOLUTION = 0.8    # (s) as in Temporal-Dynamics-GluD1-Taddy.py

T_EVOKED = np.arange(-2., 5., 0.01)   # (s) peri-stimulus time (sub-frame
                                      #  sampling: onsets are not frame-locked)
BASELINE = [-1.5, -0.5]               # (s) for the latency estimates
ONSET_LEVEL, HALF_LEVEL = 0.2, 0.5    # fraction of the peak of the early response
PEAK_WINDOW = [0., 1.]                # (s) early response (the later course
                                      #  varies: sustained, adapting, offset...)

N_BOOTSTRAP = 200

dFoF_parameters = dict(\
        roi_to_neuropil_fluo_inclusion_factor=0., # no factor here
        neuropil_correction_factor = 0.5,
        method_for_F0 = 'sliding_percentile',
        percentile=20., # percent
        sliding_window = 5*60, # seconds
        )

# %% [markdown]
# ## Functions

# %%
def segments(n):
    """ indices of the N_SEGMENTS consecutive segments of n episodes """
    return np.array_split(np.arange(n), N_SEGMENTS)


def photodiode_onsets_local(x, t0s, rate=1000.):
    """
    first rising crossing of the 50% level of the (raw) photodiode signal
        in a window around each expected onset (independent for each episode)
    -> NaN when no crossing (missing pulse)
    """
    base = np.median(x)
    thr = base+0.5*(np.percentile(x, 99.9)-base)
    lags = np.full(len(t0s), np.nan)
    for i, t0 in enumerate(t0s):
        i0 = int((t0+PD_WINDOW[0])*rate)
        seg = x[i0:i0+int((PD_WINDOW[1]-PD_WINDOW[0])*rate)]
        up = np.flatnonzero((seg[1:]>=thr) & (seg[:-1]<thr))
        if len(up)>0:
            lags[i] = (i0+up[0]+1)/rate-t0
    return lags


def evoked_matrix(t, signal, onsets, tt=T_EVOKED):
    """ episodes x time, interpolated on tt around each onset """
    return np.array([np.interp(t0+tt, t, signal) for t0 in onsets])


def latency(r, tt=T_EVOKED, level=0.5):
    """
    time where the trial-averaged response r reaches "level" x peak
        (walking back from the peak in PEAK_WINDOW, linear interpolation)
    """
    r = r-r[(tt>=BASELINE[0]) & (tt<BASELINE[1])].mean()
    win = np.flatnonzero((tt>=PEAK_WINDOW[0]) & (tt<=PEAK_WINDOW[1]))
    ip = win[np.argmax(r[win])]
    if r[ip]<=0:
        return np.nan
    rn = r/r[ip]
    i, i0 = ip, np.flatnonzero(tt>=BASELINE[1])[0]
    while (i>i0) and (rn[i-1]>=level):
        i -= 1
    if i==i0:
        return np.nan
    # crossing between i-1 and i
    return tt[i-1]+(level-rn[i-1])/(rn[i]-rn[i-1])*(tt[i]-tt[i-1])


def latency_with_ci(R, level, tt=T_EVOKED, n_boot=N_BOOTSTRAP, seed=0):
    """ latency of the mean over episodes (rows of R) + bootstrap 95% CI """
    rng = np.random.default_rng(seed)
    boot = [latency(R[rng.integers(0, len(R), len(R))].mean(0), tt, level)
                    for _ in range(n_boot)]
    return latency(R.mean(0), tt, level), np.nanpercentile(boot, [2.5, 97.5])


def analyze(filename):

    res = {'name':filename.replace('.nwb', '')}
    data = Data(os.path.join(nwb_folder, filename), verbose=False)
    res['virus'] = data.virus.split('+')[-1] # e.g. 'CamKII-Cre+shGrid1' -> 'shGrid1'
    res['subject'] = data.nwbfile.subject.subject_id
    S = data.nwbfile.stimulus

    # --- stimulus episodes (the 10min grey screen excluded), in time order
    t_start = np.array(S['time_start'].data[:,0], dtype=float)
    t_current = np.array(S['time_start_realigned'].data[:,0], dtype=float)
    duration = np.array(S['time_duration'].data[:,0], dtype=float)
    stim = np.flatnonzero(duration<MAX_STIM_DURATION)
    stim = stim[np.argsort(t_current[stim])]
    res['t_current'] = t_current[stim]
    # (the constant shift of the build removed)
    res['force_to_visualStimTimestamps'] = np.allclose(\
            t_current-ONSET_SHIFT.get(res['name'], 0.), t_start)

    # --- photodiode
    x = np.array(data.nwbfile.acquisition['Photodiode-Signal'].data[:,0])
    rate = data.nwbfile.acquisition['Photodiode-Signal'].rate
    z = []
    for t0, d in zip(t_current[stim], duration[stim]):
        pre = x[int((t0-1.5)*rate):int((t0-0.5)*rate)]
        on = x[int(t0*rate):int((t0+d)*rate)]
        z.append((on.mean()-pre.mean())/pre.std())
    res['pd_z'] = np.median(z)
    res['pd_present'] = res['pd_z']>PD_Z_THRESHOLD

    tPD = np.arange(*PD_WINDOW, 1./rate)
    res['pd_snippets'] = np.array([x[int((t0+PD_WINDOW[0])*rate):][:len(tPD)]
                                        for t0 in res['t_current']])
    res['tPD'] = tPD

    res['t_physion'] = np.full(len(stim), np.nan)
    res['pd_lag_local'] = np.full(len(stim), np.nan)
    res['physion_log'], res['physion_ok'] = '', False
    res['exclude_episodes'] = []
    if res['pd_present']:
        res['pd_lag_local'] = photodiode_onsets_local(x, res['t_current'], rate)
        # physion's realignment, as the NWB build would do it (all episodes)
        realign_physion(res, x, rate, t_start, duration, stim)
        if not res['physion_ok']:
            # retry, excluding the episodes without photodiode pulse
            #   (indices in the protocol, as in the "exclude_episodes" of the DataTable)
            missing = [int(i) for i in stim[np.isnan(res['pd_lag_local'])]]
            if len(missing)>0:
                realign_physion(res, x, rate, t_start, duration, stim,
                                exclude_episodes=missing)
                res['exclude_episodes'] = missing
        if not res['physion_ok']:
            # the NWB only has the kept episodes: when excluded ones had photodiode
            #   pulses, physion's realignment cannot be redone from the NWB.
            #   Stored onsets at a constant lag from the photodiode are already realigned.
            lag = res['pd_lag_local']
            if np.all(np.isfinite(lag)) and\
                    (np.max(np.abs(lag-np.median(lag)))<PD_DISAGREEMENT):
                res['t_physion'] = res['t_current'].copy()
                res['physion_ok'] = True
                res['physion_log'] = 'stored onsets already photodiode-realigned'
    del x

    # --- imaging
    data.build_dFoF(**dFoF_parameters, verbose=False)
    data.build_Deconvolved(Tau=TAU_DECONVOLUTION, quantity='dFoF')
    t = data.t_dFoF
    res['imaging_rate'] = 1./np.median(np.diff(t))
    res['t_imaging'] = t

    # responsive ROIs: pre vs post (pooled over all stimuli), on dFoF
    diff = pre_post_difference(t, data.dFoF, res['t_current'])
    tstat, pval = stats.ttest_1samp(diff, 0, axis=1)
    responsive = (pval<P_RESPONSIVE) & (tstat>0)
    res['n_rois'], res['n_responsive'] = len(responsive), np.sum(responsive)

    # population signal: responsive ROIs, each normalized by its evoked amplitude
    for quantity in ['dFoF', 'Deconvolved']:
        signal = getattr(data, quantity)[responsive]
        amp = pre_post_difference(t, signal, res['t_current']).mean(1)
        res['pop_%s' % quantity] = np.mean(signal/amp[:,np.newaxis], axis=0)\
                                        if np.sum(responsive)>0 else np.zeros(len(t))

    data.close()
    return res


def pre_post_difference(t, signal, onsets):
    """ ROIs x episodes: mean over POST - mean over PRE """
    cs = np.concatenate([np.zeros((signal.shape[0], 1)),
                         np.cumsum(signal, axis=1)], axis=1)
    def window_mean(w):
        i0 = np.searchsorted(t, onsets+w[0])
        i1 = np.searchsorted(t, onsets+w[1])
        return (cs[:,i1]-cs[:,i0])/(i1-i0)
    return window_mean(POST)-window_mean(PRE)


def realign_physion(res, x, rate, t_start, duration, stim, exclude_episodes=[]):
    """
    physion's realign_from_photodiode (default settings) on the stored signal,
        mapped to the stimulus episodes, and checked against the local search
    """
    md = {'time_start':t_start.copy(), 'time_duration':duration.copy()}
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        _, md = realign_from_photodiode(x, md, sampling_rate=rate,
                                        exclude_episodes=exclude_episodes,
                                        verbose=False)
    res['physion_log'] = log.getvalue().strip()
    res['t_physion'] = np.full(len(stim), np.nan)
    for i, iEp in enumerate(md['realigned_episode_indices']):
        j = np.flatnonzero(stim==iEp)
        if len(j)>0:
            res['t_physion'][j[0]] = md['time_start_realigned'][i]+\
                                        ONSET_SHIFT.get(res['name'], 0.)
    # check: same onsets as the local search, up to a constant (onset definition)
    expected = np.isfinite(res['pd_lag_local'])
    dev = (res['t_physion']-res['t_current']-res['pd_lag_local'])[expected]
    res['physion_ok'] = np.all(np.isfinite(dev)) and\
            (np.max(np.abs(dev-np.median(dev)))<PD_DISAGREEMENT)

# %% [markdown]
# ## Analysis of all files
# (a few seconds per file)

# %%
RESULTS = []
for f in FILES:
    RESULTS.append(analyze(f))
    r = RESULTS[-1]
    print('%s  photodiode: %s (z=%5.1f)   responsive ROIs: %3i/%3i  %s' % (\
            r['name'], 'yes' if r['pd_present'] else ' no', r['pd_z'],
            r['n_responsive'], r['n_rois'],
            ('' if not r['pd_present'] else\
                (r['physion_log'] if r['physion_log']=='stored onsets already photodiode-realigned' else\
                 'physion realignment ok' if r['physion_ok'] else '[!!] physion realignment FAILED')+\
                (' with exclude_episodes=%s' % r['exclude_episodes'] if r['exclude_episodes'] else ''))))

PD_FILES = [r for r in RESULTS if r['pd_present']]
NOPD_FILES = [r for r in RESULTS if not r['pd_present']]
print('\n with photodiode: %i files,  without: %i files' % (len(PD_FILES), len(NOPD_FILES)))

# files entering the latency estimates
for r in RESULTS:
    r['for_latency'] = r['n_responsive']>=MIN_RESPONSIVE
print(' too few responsive ROIs (<%i), no latency estimate: ' % MIN_RESPONSIVE,
      [r['name'] for r in RESULTS if not r['for_latency']])
PD_LAT = [r for r in PD_FILES if r['for_latency'] and r['physion_ok']]
NOPD_LAT = [r for r in NOPD_FILES if r['for_latency']]
print(' built with force_to_visualStimTimestamps (stored onsets = protocol times): %i/%i files'\
        % (sum(r['force_to_visualStimTimestamps'] for r in RESULTS), len(RESULTS)))
print(' imaging rate: %.2f Hz' % np.median([r['imaging_rate'] for r in RESULTS]))

# segment colors (first -> last)
SEG_COLORS = plt.cm.viridis(np.linspace(0.15, 1, N_SEGMENTS))
GROUP_COLORS = {True:'tab:orange', False:'tab:cyan'} # with / without photodiode

VIRUSES = sorted(np.unique([r['virus'] for r in RESULTS]),
                 key=lambda v: 'Scramble' not in v) # control first
VIRUS_COLORS = {v:('white' if 'Scramble' in v else 'lime') for v in VIRUSES}
for v in VIRUSES:
    files = [r for r in RESULTS if r['virus']==v]
    print(' %-11s: %2i files (%i with photodiode), %i mice' % (v, len(files),
            sum(r['pd_present'] for r in files), len(np.unique([r['subject'] for r in files]))))

# %% [markdown]
# ## 1) Photodiode presence

# %%
fig, ax = plt.subplots(figsize=(8,2.5))
for i, r in enumerate(RESULTS):
    ax.bar(i, r['pd_z'], color=GROUP_COLORS[r['pd_present']])
ax.axhline(PD_Z_THRESHOLD, ls=':', color='white', lw=0.8)
ax.set_xticks(range(len(RESULTS)))
ax.set_xticklabels([r['name'] for r in RESULTS], rotation=90, fontsize=6)
ax.set_ylabel('photodiode\nevoked z-score')
ax.set_title('photodiode present (orange) / absent (cyan)', fontsize=9)

# %% [markdown]
# ## 2) Photodiode around the stored onsets, per segment
# Lag > 0: the screen switches on after the stored onset.

# %%
def grid(n, ncols=8, w=2., h=1.6):
    nrows = int(np.ceil(n/ncols))
    fig, AX = plt.subplots(nrows, ncols, figsize=(w*ncols, h*nrows),
                           squeeze=False)
    for ax in AX.flatten()[n:]:
        ax.axis('off')
    return fig, AX.flatten()

if len(PD_FILES)>0:
    fig, AX = grid(len(PD_FILES))
    for ax, r in zip(AX, PD_FILES):
        for s, seg in enumerate(segments(len(r['t_current']))):
            ax.plot(1e3*r['tPD'], r['pd_snippets'][seg].mean(0),
                    color=SEG_COLORS[s], lw=0.8)
        ax.axvline(0, color='white', ls=':', lw=0.6)
        ax.set_xlim([-50, 300])
        ax.set_title(r['name'], fontsize=6)
        ax.set_yticks([])
    AX[0].set_xlabel('time from stored onset (ms)', fontsize=7)
    fig.suptitle('photodiode, mean per segment (first -> last: dark -> yellow)',
                 fontsize=9)

# %% [markdown]
# ### Photodiode lag over the recording (local search, independent per episode)
# Drift within a recording: a constant shift cannot correct it, a per-episode
# realignment can.

# %%
if len(PD_FILES)>0:
    fig, AX = plt.subplots(1, 2, figsize=(10,3))
    for r in PD_FILES:
        AX[0].plot(1e3*r['pd_lag_local'], lw=0.5, alpha=0.7)
        AX[1].plot(1e3*(r['t_physion']-r['t_current']-r['pd_lag_local']),
                   lw=0.5, alpha=0.7)
    for b in [seg[0] for seg in segments(len(PD_FILES[0]['t_current']))[1:]]:
        AX[0].axvline(b, color='white', ls=':', lw=0.5)
    AX[0].set_ylabel('photodiode lag (ms)')
    AX[1].set_ylabel('physion - local (ms)')
    AX[1].set_ylim([-100, 100])
    for ax in AX:
        ax.set_xlabel('episode #')
    AX[1].set_title('physion realignment vs local search\n(constant offset: definition of the onset)',
                    fontsize=8)

    print('photodiode lag per segment (median, ms):')
    for r in PD_FILES:
        lag_seg = [np.nanmedian(r['pd_lag_local'][seg])*1e3
                        for seg in segments(len(r['t_current']))]
        print('  %s  ' % r['name'] + ' '.join(['%6.1f' % l for l in lag_seg]) +\
              '   missing pulses: %i' % np.sum(np.isnan(r['pd_lag_local'])) +\
              ('' if r['physion_ok'] else '   [!!] physion realignment FAILED') +\
              (' (ok with exclude_episodes=%s)' % r['exclude_episodes']\
                    if r['exclude_episodes'] and r['physion_ok'] else ''))

# %% [markdown]
# ### Sanity check of physion's onset detection (example episodes)

# %%
if len(PD_FILES)>0:
    r = PD_FILES[0]
    fig, AX = plt.subplots(1, 4, figsize=(10,2))
    for ax, iEp in zip(AX, [0, 80, 160, 240]):
        ax.plot(1e3*r['tPD'], r['pd_snippets'][iEp], lw=0.6, color='white')
        ax.axvline(0, color='tab:cyan', lw=0.8, label='stored')
        ax.axvline(1e3*(r['t_physion'][iEp]-r['t_current'][iEp]), color='tab:orange',
                   lw=0.8, label='physion')
        ax.axvline(1e3*r['pd_lag_local'][iEp], color='tab:red', ls=':', lw=0.8,
                   label='50% raw')
        ax.set_xlim([-30, 150])
        ax.set_title('%s, ep. #%i' % (r['name'], iEp), fontsize=6)
        ax.set_yticks([])
    AX[0].legend(fontsize=6, frameon=False)
    AX[0].set_xlabel('time from stored onset (ms)', fontsize=7)

# %% [markdown]
# ## 3) Visually-evoked population response, per segment
# Responsive ROIs only, each normalized by its evoked amplitude
# (`QUANTITY`: dFoF or Deconvolved).
#
# ### a) With the current timestamps (= protocol times)

# %%
for r in RESULTS:
    pop = r['pop_%s' % QUANTITY]
    r['R_current'] = evoked_matrix(r['t_imaging'], pop, r['t_current'])
    r.pop('R_physion', None)
    if r['pd_present'] and r['physion_ok']:
        ok = np.isfinite(r['t_physion'])
        r['R_physion'] = np.full_like(r['R_current'], np.nan)
        r['R_physion'][ok] = evoked_matrix(r['t_imaging'], pop, r['t_physion'][ok])

def plot_evoked(files, key, title, xlim=[-1, 3]):
    fig, AX = grid(len(files))
    for ax, r in zip(AX, files):
        for s, seg in enumerate(segments(len(r['t_current']))):
            R = r[key][seg]
            R = R[np.isfinite(R[:,0])]
            m = R.mean(0)
            m -= m[(T_EVOKED>=BASELINE[0]) & (T_EVOKED<BASELINE[1])].mean()
            ax.plot(T_EVOKED, m, color=SEG_COLORS[s], lw=0.8)
        ax.axvspan(0, 2, color='white', alpha=0.1, lw=0)
        ax.axvline(0, color='white', ls=':', lw=0.6)
        ax.set_xlim(xlim)
        ax.set_title(r['name']+('' if r['for_latency'] else ' (n<%i)' % MIN_RESPONSIVE),
                     fontsize=6, color=GROUP_COLORS[r['pd_present']])
        ax.set_yticks([])
    AX[0].set_xlabel('time from onset (s)', fontsize=7)
    fig.suptitle(title, fontsize=9)
    return fig, AX

plot_evoked(RESULTS, 'R_current',
            '%s, current timestamps: evoked response per segment (first -> last: dark -> yellow)'\
                    % QUANTITY)

# %% [markdown]
# ### b) Photodiode-realigned (physion's `realign_from_photodiode`), files with a photodiode

# %%
if len(PD_FILES)>0:
    plot_evoked([r for r in PD_FILES if 'R_physion' in r], 'R_physion',
                '%s, photodiode-realigned: evoked response per segment' % QUANTITY)

# %% [markdown]
# ### Zoom on the onset: grand averages
# (files with at least `MIN_RESPONSIVE` responsive ROIs, and a successful
# realignment for the photodiode files)

# %%
def normalized_mean(R):
    m = np.nanmean(R, axis=0)
    m -= m[(T_EVOKED>=BASELINE[0]) & (T_EVOKED<BASELINE[1])].mean()
    return m/m[(T_EVOKED>=0) & (T_EVOKED<=2)].max()

def plot_grand_averages(curves, title=''):
    fig, ax = plt.subplots(figsize=(5,3))
    for files, key, label, color, ls in curves:
        if len(files)>0:
            M = np.array([normalized_mean(r[key]) for r in files])
            ax.plot(T_EVOKED, M.mean(0), color=color, ls=ls,
                    label=label+' (n=%i)' % len(files))
            ax.fill_between(T_EVOKED, M.mean(0)-stats.sem(M), M.mean(0)+stats.sem(M),
                            color=color, alpha=0.2, lw=0)
    ax.axvline(0, color='white', ls=':', lw=0.6)
    ax.axhline(0, color='white', ls=':', lw=0.6)
    ax.set_xlim([-0.5, 1.])
    ax.set_xlabel('time from onset (s)')
    ax.set_ylabel('norm. %s' % QUANTITY)
    ax.legend(fontsize=7, frameon=False)
    ax.set_title(title, fontsize=9)
    return fig, ax

plot_grand_averages([\
        (NOPD_LAT, 'R_current', 'no photodiode, current', GROUP_COLORS[False], '-'),
        (PD_LAT, 'R_current', 'photodiode, current', GROUP_COLORS[True], ':'),
        (PD_LAT, 'R_physion', 'photodiode, realigned', GROUP_COLORS[True], '-')])

# %% [markdown]
# ## 4) Response latency per segment (stability)
# Latency of the mean over the episodes of each segment, ± bootstrap 95% CI.

# %%
for r in RESULTS:
    for key in ['R_current', 'R_physion']:
        for label in ['onset', 'half']:
            for suffix in ['', '_CI', '_all']:
                r.pop('%s_%s%s' % (label, key, suffix), None)
        if (key not in r) or not r['for_latency']:
            continue
        for label, level in [('onset', ONSET_LEVEL), ('half', HALF_LEVEL)]:
            L, CI = [], []
            for seg in segments(len(r['t_current'])):
                R = r[key][seg]
                l, ci = latency_with_ci(R[np.isfinite(R[:,0])], level)
                L.append(l); CI.append(ci)
            r['%s_%s' % (label, key)] = np.array(L)
            r['%s_%s_CI' % (label, key)] = np.array(CI)
            # whole recording
            R = r[key][np.isfinite(r[key][:,0])]
            r['%s_%s_all' % (label, key)] = latency(R.mean(0), level=level)

fig, AX = plt.subplots(2, 2, figsize=(9,6), sharey='row')
xs = np.arange(N_SEGMENTS)
for row, label in enumerate(['onset', 'half']):
    for col, (key, title) in enumerate([('R_current', 'current timestamps'),
                                        ('R_physion', 'photodiode-realigned')]):
        ax = AX[row][col]
        for i, r in enumerate(RESULTS):
            if '%s_%s' % (label, key) not in r:
                continue
            L, CI = r['%s_%s' % (label, key)], r['%s_%s_CI' % (label, key)]
            jit = np.random.default_rng(i).uniform(-.15, .15)
            ax.errorbar(xs+jit, 1e3*L, yerr=1e3*np.abs(CI.T-L), lw=0.5,
                        color=GROUP_COLORS[r['pd_present']], alpha=0.6,
                        marker='o', ms=2)
        ax.axhline(0, color='white', ls=':', lw=0.6)
        ax.set_xticks(xs)
        ax.set_xticklabels(['%i/%i' % (s+1, N_SEGMENTS) for s in xs])
        ax.set_title(title, fontsize=9)
    AX[row][0].set_ylabel('%s latency (ms)\n(%i%% of peak)' % (label,
                        100*(ONSET_LEVEL if label=='onset' else HALF_LEVEL)))
AX[1][0].set_xlabel('segment of the recording')
AX[1][1].set_xlabel('segment of the recording')
fig.suptitle('%s -- orange: with photodiode, cyan: without' % QUANTITY, fontsize=9)
fig.tight_layout()

# %% [markdown]
# ### Do the neural latencies track the photodiode lag?
# Current timestamps, photodiode files: if the neural latency of each segment
# follows the photodiode lag of that segment (slope ~1), the neural latency is a
# valid sensor of the misalignment, which justifies using it for the files
# without a photodiode.

# %%
if len(PD_LAT)>0:
    X, Y = [], []
    for r in PD_LAT:
        X += [np.nanmedian((r['t_physion']-r['t_current'])[seg])
                        for seg in segments(len(r['t_current']))]
        Y += list(r['half_R_current'])
    X, Y = np.array(X), np.array(Y)
    ok = np.isfinite(X) & np.isfinite(Y)
    # within-file variations only (the files differ in their absolute latency)
    Xc = np.concatenate([x-x.mean() for x in np.split(X, len(PD_LAT))])
    Yc = np.concatenate([y-np.nanmean(y) for y in np.split(Y, len(PD_LAT))])
    okc = np.isfinite(Xc) & np.isfinite(Yc)
    fit = stats.linregress(Xc[okc], Yc[okc])

    fig, AX = plt.subplots(1, 2, figsize=(7,3.2))
    AX[0].plot(1e3*X[ok], 1e3*Y[ok], 'o', ms=3, color=GROUP_COLORS[True], alpha=0.7)
    AX[0].set_xlabel('photodiode shift (ms)')
    AX[0].set_ylabel('half-rise latency,\ncurrent timestamps (ms)')
    AX[1].plot(1e3*Xc[okc], 1e3*Yc[okc], 'o', ms=3, color=GROUP_COLORS[True], alpha=0.7)
    lim = np.array(AX[1].get_xlim())
    AX[1].plot(lim, lim, ':', color='white', lw=0.6, label='identity')
    AX[1].plot(lim, fit.intercept*1e3+fit.slope*lim, '-', color='white', lw=0.8,
               label='slope %.2f (r=%.2f, p=%.0e)' % (fit.slope, fit.rvalue, fit.pvalue))
    AX[1].legend(fontsize=6, frameon=False)
    AX[1].set_xlabel('photodiode shift,\nwithin file (ms)')
    AX[1].set_ylabel('latency, within file (ms)')
    fig.tight_layout()

# %% [markdown]
# ## 5) Summary and recommended settings
#
# - **Files with a photodiode**: physion's realignment gives the screen onset of
#   each episode, drift included: its latency is the reference.
# - **Files without a photodiode**: only a constant shift of the protocol times
#   is possible: the one that brings their latency to the reference. The
#   latency of one file is noisy (± a few tens of ms, see the check above):
#   trust the median over files more than the shift of each file.
#
# With `QUANTITY = 'Deconvolved'` the response starts before the onset even
# with the photodiode realignment: the AR(1) deconvolution assumes an
# instantaneous calcium rise and places part of the activity before the
# (finite) GCaMP rise. That is not a stimulus-alignment problem: check the
# alignment on dFoF.
#
# What these data cannot tell is the absolute delay of the imaging timestamps
# (Prairie `relativeTime` + hard-coded `TwoP_trigger_delay=0.1` s): it shifts
# all recordings equally. Note that a frame timestamp marks the start of the
# frame, and the linear interpolation between frames makes a rise appear up to
# one frame (~34 ms) early.

# %%
def med(files, key):
    v = [r[key] for r in files if key in r]
    return np.nanmedian(v) if len(v)>0 else np.nan

ref_onset = med(PD_LAT, 'onset_R_physion_all')
ref_half = med(PD_LAT, 'half_R_physion_all')

print('%s latencies, median over files (ms):     onset (%i%%)   half-rise (%i%%)' % (\
        QUANTITY, 100*ONSET_LEVEL, 100*HALF_LEVEL))
print('  no photodiode,  current timestamps  :   %7.1f       %7.1f' % (\
        1e3*med(NOPD_LAT, 'onset_R_current_all'), 1e3*med(NOPD_LAT, 'half_R_current_all')))
print('  photodiode,     current timestamps  :   %7.1f       %7.1f' % (\
        1e3*med(PD_LAT, 'onset_R_current_all'), 1e3*med(PD_LAT, 'half_R_current_all')))
print('  photodiode,     realigned (reference):  %7.1f       %7.1f' % (\
        1e3*ref_onset, 1e3*ref_half))

print('\nper file:')
print('  file                 photodiode   setting')
for r in RESULTS:
    r['recommended_shift'] = np.nan
    if r['pd_present']:
        setting = 'photodiode realignment (force_to_visualStimTimestamps: No)'
        if r['exclude_episodes']:
            setting += ', exclude_episodes: %s' % ','.join(str(i) for i in r['exclude_episodes'])
        if not r['physion_ok']:
            setting = '[!!] photodiode realignment fails: check by hand'
    elif r['for_latency']:
        # true onset = stored + shift  ->  latency_true = latency_current - shift
        r['recommended_shift'] = r['half_R_current_all']-ref_half
        setting = 'protocol times, estimated shift: %+.0f ms' % (1e3*r['recommended_shift'])
    else:
        setting = 'protocol times (too few responsive ROIs to estimate a shift)'
    print('  %s     %s      %s' % (r['name'], 'yes' if r['pd_present'] else ' no', setting))

if len(NOPD_LAT)>0:
    shifts = np.array([r['recommended_shift'] for r in NOPD_LAT])
    print('\n  -> no-photodiode files: shift of the protocol times: %+.0f ms'
          ' (median, IQR %+.0f..%+.0f ms)' % tuple(1e3*np.nanpercentile(shifts, [50, 25, 75])))

# %% [markdown]
# ### Check: the no-photodiode files with the estimated constant shift

# %%
if len(NOPD_LAT)>0 and len(PD_LAT)>0:
    shift = np.nanmedian([r['recommended_shift'] for r in NOPD_LAT])
    for r in NOPD_LAT:
        r['R_shifted'] = evoked_matrix(r['t_imaging'], r['pop_%s' % QUANTITY],
                                       r['t_current']+shift)
    plot_grand_averages([\
            (NOPD_LAT, 'R_current', 'no photodiode, current', GROUP_COLORS[False], ':'),
            (NOPD_LAT, 'R_shifted', 'no photodiode, shifted %+.0f ms' % (1e3*shift),
                    GROUP_COLORS[False], '-'),
            (PD_LAT, 'R_physion', 'photodiode, realigned', GROUP_COLORS[True], '-')])

# %% [markdown]
# ## 6) Split by virus
# Each file with its best alignment: photodiode-realigned when the photodiode
# is present, protocol times + the estimated constant shift otherwise.
# Files with too few responsive ROIs (or a failed realignment) are left out.

# %%
for r in RESULTS:
    r.pop('R_best', None)
    if r['pd_present'] and ('R_physion' in r):
        r['R_best'] = r['R_physion']
    elif (not r['pd_present']) and ('R_shifted' in r):
        r['R_best'] = r['R_shifted']
BEST = [r for r in RESULTS if ('R_best' in r) and r['for_latency']]

# latency of each segment, and of the whole recording, with the best alignment
for r in BEST:
    for label, level in [('onset', ONSET_LEVEL), ('half', HALF_LEVEL)]:
        L, CI = [], []
        for seg in segments(len(r['t_current'])):
            R = r['R_best'][seg]
            l, ci = latency_with_ci(R[np.isfinite(R[:,0])], level)
            L.append(l); CI.append(ci)
        r['%s_R_best' % label] = np.array(L)
        r['%s_R_best_CI' % label] = np.array(CI)
        R = r['R_best'][np.isfinite(r['R_best'][:,0])]
        r['%s_R_best_all' % label] = latency(R.mean(0), level=level)

# %% [markdown]
# ### Grand averages around the onset, per virus

# %%
fig, AX = plt.subplots(1, len(VIRUSES)+1, figsize=(4.*(len(VIRUSES)+1), 3),
                       sharey=True)
for ax, v in zip(AX, VIRUSES):
    for files, key, label, color, ls in [\
            ([r for r in NOPD_LAT if r['virus']==v], 'R_current',
                    'no photodiode, current', GROUP_COLORS[False], ':'),
            ([r for r in NOPD_LAT if r['virus']==v], 'R_shifted',
                    'no photodiode, shifted', GROUP_COLORS[False], '-'),
            ([r for r in PD_LAT if r['virus']==v], 'R_current',
                    'photodiode, current', GROUP_COLORS[True], ':'),
            ([r for r in PD_LAT if r['virus']==v], 'R_physion',
                    'photodiode, realigned', GROUP_COLORS[True], '-')]:
        files = [r for r in files if key in r]
        if len(files)>0:
            M = np.array([normalized_mean(r[key]) for r in files])
            ax.plot(T_EVOKED, M.mean(0), color=color, ls=ls,
                    label=label+' (n=%i)' % len(files))
            ax.fill_between(T_EVOKED, M.mean(0)-stats.sem(M), M.mean(0)+stats.sem(M),
                            color=color, alpha=0.2, lw=0)
    ax.set_title(v, fontsize=9, color=VIRUS_COLORS[v])
# both viruses, best alignment
for v in VIRUSES:
    files = [r for r in BEST if r['virus']==v]
    if len(files)>0:
        M = np.array([normalized_mean(r['R_best']) for r in files])
        AX[-1].plot(T_EVOKED, M.mean(0), color=VIRUS_COLORS[v],
                    label='%s (n=%i)' % (v, len(files)))
        AX[-1].fill_between(T_EVOKED, M.mean(0)-stats.sem(M), M.mean(0)+stats.sem(M),
                            color=VIRUS_COLORS[v], alpha=0.2, lw=0)
AX[-1].set_title('best alignment', fontsize=9)
for ax in AX:
    ax.axvline(0, color='white', ls=':', lw=0.6)
    ax.axhline(0, color='white', ls=':', lw=0.6)
    ax.set_xlim([-0.5, 1.])
    ax.set_xlabel('time from onset (s)')
    ax.legend(fontsize=6, frameon=False, loc='lower right')
AX[0].set_ylabel('norm. %s' % QUANTITY)
fig.tight_layout()

# %% [markdown]
# ### Latency per segment, per virus (best alignment)

# %%
fig, AX = plt.subplots(2, len(VIRUSES), figsize=(4.5*len(VIRUSES), 6),
                       sharey='row', squeeze=False)
xs = np.arange(N_SEGMENTS)
for row, label in enumerate(['onset', 'half']):
    for col, v in enumerate(VIRUSES):
        ax = AX[row][col]
        files = [r for r in BEST if r['virus']==v]
        for i, r in enumerate(files):
            L, CI = r['%s_R_best' % label], r['%s_R_best_CI' % label]
            jit = np.random.default_rng(i).uniform(-.15, .15)
            ax.errorbar(xs+jit, 1e3*L, yerr=1e3*np.abs(CI.T-L), lw=0.5,
                        color=GROUP_COLORS[r['pd_present']], alpha=0.6,
                        marker='o', ms=2)
        # median over files
        M = np.nanmedian([r['%s_R_best' % label] for r in files], axis=0)
        ax.plot(xs, 1e3*M, '-', color=VIRUS_COLORS[v], lw=2)
        ax.axhline(0, color='white', ls=':', lw=0.6)
        ax.set_xticks(xs)
        ax.set_xticklabels(['%i/%i' % (s+1, N_SEGMENTS) for s in xs])
        ax.set_title('%s (n=%i files)' % (v, len(files)), fontsize=9,
                     color=VIRUS_COLORS[v])
    AX[row][0].set_ylabel('%s latency (ms)\n(%i%% of peak)' % (label,
                        100*(ONSET_LEVEL if label=='onset' else HALF_LEVEL)))
for ax in AX[1]:
    ax.set_xlabel('segment of the recording')
fig.suptitle('%s, best alignment -- orange: with photodiode, cyan: without,'
             ' thick: median over files' % QUANTITY, fontsize=9)
fig.tight_layout()

# %% [markdown]
# ### Latencies per virus
# A latency difference between the viruses would bias the comparison of
# their responses in fixed windows: is there one?

# %%
print('%s latencies (ms, whole recording), median [IQR] over files:' % QUANTITY)
for alignment, key, files_all in [('current timestamps', 'R_current',
                                   [r for r in RESULTS if r['for_latency']]),
                                  ('best alignment', 'R_best', BEST)]:
    print('\n  %s' % alignment)
    for label in ['onset', 'half']:
        values = {}
        for v in VIRUSES:
            values[v] = np.array([r['%s_%s_all' % (label, key)] for r in files_all
                                  if r['virus']==v and ('%s_%s_all' % (label, key)) in r])
            values[v] = values[v][np.isfinite(values[v])]
        line = '    %-6s' % label
        for v in VIRUSES:
            q = 1e3*np.percentile(values[v], [50, 25, 75])
            line += '   %s: %5.1f [%5.1f, %5.1f] (n=%2i)' % (v, *q, len(values[v]))
        if len(VIRUSES)==2:
            line += '   Mann-Whitney p=%.2f' % stats.mannwhitneyu(*values.values()).pvalue
        print(line)

# %%
# %% [markdown]
# ## 7) Check of the excluded episodes: `2026_08_12-22-49-18`
# Episodes 27,32: no photodiode pulse; episode 29: first pulse missing (onset
# put 0.5 s late). DataTable: `exclude_episodes: 27,32` for the first rebuild,
# `27,29,32` since 2026-12-29. The excluded episodes are found here by comparing
# the stored protocol times with the raw protocol: this works for both builds.
# Are the stimulus parameters of all the kept episodes on the right episode?
# A shift would show as:
# - a jump of one inter-episode period (6 s) in "realigned - protocol time"
# - stimulus labels not matching the raw protocol
# - stimulus decoding at its best for shifted labels, after episodes 27/32

# %%
CHECK_FILE = '2026_08_12-22-49-18'
# raw protocol (all 321 episodes), in the processed data
RAW_VISUAL_STIM = os.path.join(folder, 'processed', '2026_08_12', '22-49-18', 'visual-stim.npy')

data = Data(os.path.join(nwb_folder, CHECK_FILE+'.nwb'), verbose=False)
S = data.nwbfile.stimulus
n_ep = len(S['time_start'].data[:,0])
raw = np.load(RAW_VISUAL_STIM, allow_pickle=True).item()
n_raw = len(raw['time_start'])
# protocol index of each stored episode (the protocol times are unique)
t_raw = np.array(raw['time_start'], dtype=float)
kept = np.array([np.argmin(np.abs(t_raw-t0)) for t0 in S['time_start'].data[:,0]])
EXCLUDED = list(np.setdiff1d(np.arange(n_raw), kept))
print('%i stored episodes, %i in the protocol, excluded: %s' % (n_ep, n_raw,
        [int(i) for i in EXCLUDED]))

# --- 1) stimulus labels: stored vs raw protocol at the kept indices
for key in ['protocol_id', 'angle', 'contrast', 'time_start', 'time_duration']:
    stored = np.array(S[key].data[:,0], dtype=float)
    raw_kept = np.array([np.nan if v is None else v for v in raw[key]], dtype=float)[kept]
    raw_kept[np.isnan(raw_kept)] = 666 # None -> 666 in the NWB
    print('  %-14s stored == raw protocol at the kept indices: %s' % (key,
                np.allclose(stored, raw_kept)))

# --- 2) timing: realigned - protocol time, along the episodes
t_protocol = np.array(raw['time_start'], dtype=float)
t_realigned = np.array(S['time_start_realigned'].data[:,0])
lag = t_realigned-t_protocol[kept]
print('  realigned - protocol: %.0f..%.0f ms, largest step between episodes: %.0f ms' % (\
        1e3*lag.min(), 1e3*lag.max(), 1e3*np.max(np.abs(np.diff(lag)))))
# single outliers (e.g. a missing first pulse of the square: onset put on the next pulse)
local = np.array([np.median(lag[max(0, i-3):i+4]) for i in range(n_ep)])
for i in np.flatnonzero(np.abs(lag-local)>0.2):
    print('  [!!] protocol episode #%i: lag %.0f ms vs %.0f ms for its neighbours' % (\
            kept[i], 1e3*lag[i], 1e3*local[i]))

# %%
# --- 3) photodiode and population response around the excluded episodes
data.build_dFoF(**dFoF_parameters, verbose=False)
t = data.t_dFoF
PD = data.nwbfile.acquisition['Photodiode-Signal']
x, rate = np.array(PD.data[:,0]), PD.rate
diff = pre_post_difference(t, data.dFoF, t_realigned)
tstat, pval = stats.ttest_1samp(diff, 0, axis=1)
responsive = (pval<P_RESPONSIVE) & (tstat>0)
pop = np.mean(data.dFoF[responsive]/diff[responsive].mean(1)[:,np.newaxis], axis=0)

# expected onset of every protocol episode: protocol time + lag of the neighbours
lag_all = np.interp(np.arange(n_raw), kept, lag)
t_expected = t_protocol+lag_all

fig, AX = plt.subplots(2, 1, figsize=(10,4), sharex=True)
episodes = np.arange(min(EXCLUDED)-3, max(EXCLUDED)+4)
for iEp in episodes:
    color = 'tab:red' if iEp in EXCLUDED else 'white'
    tt = np.arange(-1, 4, 1./rate)
    xs = np.interp(t_expected[iEp]+tt, np.arange(len(x))/rate, x)
    ts_ = np.arange(-1, 4, 0.01)
    AX[0].plot(t_expected[iEp]+tt, xs, color=color, lw=0.5)
    AX[1].plot(t_expected[iEp]+ts_, np.interp(t_expected[iEp]+ts_, t, pop),
               color=color, lw=0.8)
    for ax in AX:
        ax.axvspan(t_expected[iEp], t_expected[iEp]+2, color=color, alpha=0.1, lw=0)
    AX[0].annotate('#%i' % iEp, (t_expected[iEp], AX[0].get_ylim()[1]), fontsize=7,
                   color=color, va='top')
AX[0].set_ylabel('photodiode')
AX[1].set_ylabel('pop. dFoF\n(norm.)')
AX[1].set_xlabel('time (s)')
AX[0].set_title('%s: protocol episodes %i-%i, excluded ones in red' % (CHECK_FILE,
                    episodes[0], episodes[-1]), fontsize=9)

# evoked response at the expected time of the excluded episodes vs the others
R = evoked_matrix(t, pop, t_expected)
evoked = R[:,(T_EVOKED>=0) & (T_EVOKED<2)].mean(1)-R[:,(T_EVOKED>=-1) & (T_EVOKED<0)].mean(1)
stim_eps = np.flatnonzero(np.array(raw['time_duration'])<MAX_STIM_DURATION)
print('evoked population response (norm.):  kept episodes: median %.2f [5th-95th: %.2f, %.2f]' % (\
        np.median(evoked[np.setdiff1d(stim_eps, EXCLUDED)]),
        *np.percentile(evoked[np.setdiff1d(stim_eps, EXCLUDED)], [5, 95])))
for iEp in EXCLUDED:
    print('    excluded episode #%i (%s, angle %s, contrast %s): %.2f' % (iEp,
            ['grey', 'low-c', 'mid-c', 'high-c', 'contrast-s.'][raw['protocol_id'][iEp]],
            raw['angle'][iEp], raw['contrast'][iEp], evoked[iEp]))

# %% [markdown]
# ### Selectivity before vs after the excluded episodes
# Orientation decoding from the responsive ROIs (nearest template, correlation),
# with templates from the late episodes (protocol index > `REF_START`), tested on
# the episodes before #27, between #27 and #32, and after #32: with labels
# shifted by -2..+2 episodes. Correct labels: best decoding at shift 0 in every
# segment, and the same accuracy before and after.

# %%
REF_START = 100
SHIFTS = np.arange(-2, 3)

angle = np.array(S['angle'].data[:,0])
pid = np.array(S['protocol_id'].data[:,0])
tuning = np.isin(pid, [1, 2, 3]) # orientation tuning protocols (low/mid/high contrast)
resp = diff[responsive]          # ROIs x stored episodes
resp = (resp-resp.mean(1, keepdims=True))/resp.std(1, keepdims=True)
angles = np.unique(angle[tuning])

ref = tuning & (kept>REF_START)
templates = np.array([resp[:, ref & (angle==a)].mean(1) for a in angles])

def decode(iEp):
    c = [np.corrcoef(resp[:,iEp], tpl)[0,1] for tpl in templates]
    return angles[np.argmax(c)]

decoded = np.array([decode(i) for i in range(n_ep)])

SEGMENTS = {'before #27':np.flatnonzero(tuning & (kept<27)),
            '#27-#32':np.flatnonzero(tuning & (kept>27) & (kept<32)),
            'after #32 (to %i)' % REF_START:np.flatnonzero(tuning & (kept>32) & (kept<=REF_START))}

fig, ax = plt.subplots(figsize=(4.5,3))
for (label, eps), color in zip(SEGMENTS.items(), ['tab:cyan', 'tab:olive', 'tab:orange']):
    acc = []
    for s in SHIFTS:
        ok = (eps+s>=0) & (eps+s<n_ep)
        acc.append(np.mean(decoded[eps[ok]]==angle[eps[ok]+s]))
    ax.plot(SHIFTS, 100*np.array(acc), 'o-', color=color,
            label='%s (n=%i)' % (label, len(eps)))
    print('%-22s accuracy per label shift %s: %s' % (label, list(SHIFTS),
            ' '.join('%3.0f%%' % (100*a) for a in acc)))
ax.axhline(100/len(angles), color='white', ls=':', lw=0.6, label='chance')
ax.set_xticks(SHIFTS)
ax.set_xlabel('label shift (episodes)')
ax.set_ylabel('orientation decoding (%)')
ax.legend(fontsize=6, frameon=False)
ax.set_title(CHECK_FILE, fontsize=9)

# %%
