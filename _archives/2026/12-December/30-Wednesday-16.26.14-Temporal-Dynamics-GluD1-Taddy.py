# %% [markdown]
# # Build Deconvolved Responses across Conditions
#
# Dataset: PYR cells, CamKII-Cre+shGrid1 (GluD1 KO) vs CamKII-Cre+shScramble (control),
# protocols: orientation tuning at 3 contrasts (20%, 50%, 100%) and contrast sensitivity.
#
# NWBs rebuilt on 2026-12-29 with the stimulus onsets realigned (photodiode when
# present, and a constant shift for all recordings, see the "notes" column and the
# "Changelog" sheet of the DataTable, and Stim-Alignment-GluD1-Taddy.py).

# %%
import os

import os, sys , shutil 
import multiprocessing
import numpy as np
from scipy import stats

sys.path += ['physion/src']

from physion.analysis.read_NWB\
                import scan_folder_for_NWBfiles, Data
from physion.analysis.episodes.build import EpisodeData
import physion.utils.plot_tools as pt

parallelized, debug = False, False 

# Virus order and colors: the control (shScramble) first in white,
#   the knock-down (shGrid1, GluD1) in green
#   (virus names: "CamKII-Cre+shScramble", "CamKII-Cre+shGrid1")
SCRAMBLE_KEYWORD = 'Scramble'  # Will match any virus name containing 'Scramble'
KD_KEYWORD = 'shGrid1'  # Will match any virus name containing 'shGrid1'

def sort_viruses_by_order(virus_list):
    """Sort viruses so that scramble comes first, then shGrid1"""
    # Separate into scramble and non-scramble
    scramble_viruses = [v for v in virus_list if SCRAMBLE_KEYWORD in v]
    other_viruses = [v for v in virus_list if SCRAMBLE_KEYWORD not in v]
    # Put scramble first, then others (one scramble and one shGrid1)
    return scramble_viruses + other_viruses

def get_virus_color(virus_name):
    """Get color for a virus: white for scramble, lime green for shGrid1"""
    if SCRAMBLE_KEYWORD in virus_name:
        return 'white'
    else:
        return 'lime'  # Bright green

# %% [markdown]
# ## Preprocessing settings
#
# A dictionary, the keys not specified are taken from `DEFAULT_SETTINGS`, e.g.:
# - `dict()`, the default: deconvolved dFoF                   -> `dFoF-n0.7-d1.3`
# - `dict(signal='correctedFluo')`                            -> `cF-n0.7-d1.3`
# - `dict(deconvolve=False)`                                  -> `dFoF-n0.7`
# - `dict(neuropil_correction_factor=0.5, Zscore=True)`       -> `dFoF-n0.5-d1.3-Z`
# - `dict(response_window=[0,2], stat_test='ttest')`          -> `dFoF-n0.7-d1.3-r0_2-ttest`
#
# The name (see `settings_name`) is used in the filenames and in the figures.

# %%
DEFAULT_SETTINGS = dict(\
        # signal: 'dFoF', i.e. (correctedFluo-F0)/F0
        #      or 'correctedFluo', i.e. rawFluo - factor x neuropil (arbitrary fluo. units)
        signal = 'dFoF',
        neuropil_correction_factor = 0.7,
        # then, optionally (in this order):
        deconvolve = True,
        Tau = 1.3, # (s) for the deconvolution
        Zscore = False, # over the whole recording, for each ROI
        # F0, it also selects the valid ROIs (positive F0), for all signals:
        method_for_F0 = 'sliding_percentile',
        percentile = 20., # percent
        sliding_window = 5*60, # seconds
        roi_to_neuropil_fluo_inclusion_factor = 0., # no factor here
        # minimum number of valid ROIs, the files with less ROIs are excluded:
        min_ROIs = 50,
        # response of an episode: mean over response_window - mean over baseline_window
        response_window = [0., 1.5],  # (s) from the stimulus onset
        baseline_window = [-1.5, 0.], # (s)
        # responsive ROIs: test between the two windows, over the episodes of a condition
        stat_test = 'anova',     # 'anova' (unpaired), 'ttest' (paired) or 'wilcoxon' (paired)
        stat_sign = 'positive',  # 'positive', 'negative' or 'both'
        stat_threshold = 0.05,   # on the p-value
        )

# short names of the parameters that are in the name only if different from the default
SHORT_NAMES = dict(method_for_F0='F0', percentile='p', sliding_window='w',
                   roi_to_neuropil_fluo_inclusion_factor='inc', min_ROIs='min',
                   response_window='r', baseline_window='b',
                   stat_test='', stat_sign='', stat_threshold='a')

# values used in the files saved before those parameters were in the settings
FORMER_SETTINGS = dict(response_window=[0., 1.], baseline_window=[-1., 0.],
                       stat_test='anova', stat_sign='positive', stat_threshold=0.05)

def full_settings(settings):
    """ settings completed with the default values """
    unknown = [key for key in settings if key not in DEFAULT_SETTINGS]
    if len(unknown)>0:
        raise ValueError('settings not recognized: %s, choose from: %s' %\
                                (unknown, list(DEFAULT_SETTINGS)))
    settings = {**DEFAULT_SETTINGS, **settings}
    if settings['signal'] not in ['dFoF', 'correctedFluo']:
        raise ValueError('"signal" should be either "dFoF" or "correctedFluo"')
    if not (0<=settings['neuropil_correction_factor']<=1):
        raise ValueError('"neuropil_correction_factor" should be in [0,1]')
    for key in ['response_window', 'baseline_window']:
        settings[key] = [float(x) for x in settings[key]]
        if len(settings[key])!=2 or settings[key][0]>=settings[key][1]:
            raise ValueError('"%s" should be [start, end] in s' % key)
    for key, values in [('stat_test', ['anova', 'ttest', 'wilcoxon']),
                        ('stat_sign', ['positive', 'negative', 'both'])]:
        if settings[key] not in values:
            raise ValueError('"%s" should be in %s' % (key, values))
    return settings

def settings_name(settings):
    """
    compressed name of the settings:
        signal - n<neuropil factor> [- d<Tau>, if deconvolved] [- Z, if z-scored]
            [- other parameters, only if different from the default]
    """
    settings = full_settings(settings)
    name = {'dFoF':'dFoF', 'correctedFluo':'cF'}[settings['signal']]
    name += '-n%g' % settings['neuropil_correction_factor']
    if settings['deconvolve']:
        name += '-d%g' % settings['Tau']
    if settings['Zscore']:
        name += '-Z'
    for key, short in SHORT_NAMES.items():
        if settings[key]!=DEFAULT_SETTINGS[key]:
            value = settings[key]
            if type(value)==list: # window
                value = '%g_%g' % tuple(value)
            elif type(value)!=str:
                value = '%g' % value
            name += '-%s%s' % (short, value)
    return name

def scale_and_label(settings):
    """ scale and label of the responses in the figures """
    settings = full_settings(settings)
    label = {'dFoF':'$\\Delta$F/F', 'correctedFluo':'corr. fluo.'}[settings['signal']]
    if settings['deconvolve']:
        label = 'deconv. '+label
    if settings['Zscore']:
        return 1., '$\\delta$ %s (z-score)' % label
    elif settings['signal']=='correctedFluo':
        return 1., '$\\delta$ %s (a.u.)' % label
    elif settings['deconvolve']:
        return 100., '$\\delta$ %s (10$^2$ a.u.)' % label
    else:
        return 100., '$\\delta$ %s (%%)' % label

# settings to be processed and analyzed below
SETTINGS = [\
    dict(), # default: dFoF, neuropil factor 0.7, deconvolved
    # dict(signal='correctedFluo'),
    ]
for settings in SETTINGS:
    print(' - %s' % settings_name(settings))

# %%
# folder = r'E:\DATA\Taddy\PN_shGrid1-2026\NWBs'

folder = os.path.join(os.path.expanduser('~'),'DATA','Taddy',
                'PYR_GluD1KO-vs-WT_Tuning-Contrast_2026')

nwb_folder = os.path.join(folder, 'NWBs')   # NWB files
temp_folder = os.path.join(folder, 'temp')  # episode responses of each file
print(f"Data folder: {folder}")
print(f"NWB folder exists: {os.path.exists(nwb_folder)}")

notebook_folder =\
    os.path.join(os.path.expanduser('~'), 
        'OneDrive - ICM', 'Lab-Notebook', 'Projects', 'Taddy-GluN3', 'figs')

os.makedirs(os.path.join(folder, 'summary'), exist_ok=True)

def temp_file(protocol, filename, settings):
    """ file of the episode responses of a NWB file for a protocol """
    return os.path.join(temp_folder, 'tempResponse-%s-%s-%s.npy' %\
                (settings_name(settings), protocol, os.path.basename(filename).replace('.nwb','')))

def plasticity_file(filename, settings):
    """ file of the episode responses of a NWB file, all protocols in time order
            (read by Plasticity-in-Session-GluD1-Taddy.py) """
    return os.path.join(temp_folder, 'plasticityResponse-%s-%s.npy' %\
                (settings_name(settings), os.path.basename(filename).replace('.nwb','')))

def excluded_file(filename, settings):
    """ file with the number of valid ROIs, for the NWB files excluded (not enough ROIs) """
    return os.path.join(temp_folder, 'excluded-%s-%s.txt' %\
                (settings_name(settings), os.path.basename(filename).replace('.nwb','')))

def same_settings(saved, settings):
    """
    True if a file with the "saved" settings is valid for "settings"
        (the default values are not in the name: they could have been modified since)
    "min_ROIs" only selects the files, it does not change their content: not compared
    """
    settings = full_settings(settings)
    return full_settings({**FORMER_SETTINGS, **saved, 'min_ROIs':settings['min_ROIs']})==settings

def load_response(protocol, filename, settings):
    """ episode responses of a NWB file, None if there is no file """
    fn = temp_file(protocol, filename, settings)
    if not os.path.isfile(fn):
        return None
    responses = np.load(fn, allow_pickle=True).item()
    if responses['nROIs_final']<full_settings(settings)['min_ROIs']:
        return None
    if not same_settings(responses['settings'], settings):
        raise ValueError('"%s" was generated with other settings, recompute it' % fn)
    return responses

def is_processed(filename, settings):
    """ True if there is nothing to compute for a NWB file with those settings """
    fn = excluded_file(filename, settings)
    if os.path.isfile(fn):
        with open(fn) as f:
            nROIs = f.read().strip()
        # still excluded with the current minimum ?
        if nROIs!='' and int(nROIs)<max(full_settings(settings)['min_ROIs'], 1):
            return True
    # (plasticity file: the last one written by process_file)
    fn = plasticity_file(filename, settings)
    return os.path.isfile(fn) and\
            same_settings(np.load(fn, allow_pickle=True).item()['settings'], settings)

pt.set_style('dark')

# %%
 
PROTOCOLS = [\
    'tuning-low-contrast',
    'tuning-mid-contrast',
    'tuning-high-contrast',
    'contrast-sensitivity']

dataset = scan_folder_for_NWBfiles(\
        nwb_folder,
            for_protocols=PROTOCOLS
            )
# filenames = [\
#     '2026_05_27-11-14-42',
#     '2026_05_27-12-07-51',
#     '2026_05_27-15-22-16',
#     '2026_05_27-16-09-09',
#     '2026_05_27-17-33-00',
#     '2026_05_27-18-21-36',
#     '2026_05_28-11-07-49',
#     '2026_05_28-11-53-20',
#     '2026_05_28-14-10-53',
#     '2026_05_28-15-42-35',
#     '2026_05_28-16-41-01',
#     '2026_08_11-21-30-59',
#     '2026_08_11-22-25-50',
#     '2026_08_12-14-43-12',
#     '2026_08_12-15-42-56',
#     '2026_08_12-17-18-57',
#     '2026_08_12-19-58-59',
#     '2026_08_12-20-56-21',
#     '2026_08_12-22-02-28',
#     '2026_10_26-17-56-15',
#     '2026_10_26-19-02-09',
#     ]
# dataset = scan_folder_for_NWBfiles(nwb_folder, for_protocols=PROTOCOLS, from_filenames=filenames)
# %%
def build_signal(data, settings):
    """
    builds the signal of the ROIs with the preprocessing settings
        returns the name of the attribute of "data", e.g. "dFoF", "Zscore_Deconvolved"
    """
    settings = full_settings(settings)
    # dFoF always built: it selects the valid ROIs (positive F0), also for correctedFluo
    data.build_dFoF(with_correctedFluo_and_F0=True, verbose=False,
                    **{key:settings[key] for key in ['neuropil_correction_factor',
                                                     'method_for_F0',
                                                     'percentile',
                                                     'sliding_window',
                                                     'roi_to_neuropil_fluo_inclusion_factor']})
    quantity = settings['signal']
    if data.nROIs==0:
        return quantity # no valid ROI (e.g. neuropil factor too high), nothing to process
    if settings['deconvolve']:
        data.build_Deconvolved(Tau=settings['Tau'],
                               quantity=quantity, verbose=False)
        quantity = 'Deconvolved'
    if settings['Zscore']:
        data.build_Zscore(quantity)
        quantity = 'Zscore_%s' % quantity
        # constant signals (std=0, e.g. nothing deconvolved) give NaNs, set to 0
        setattr(data, quantity, np.nan_to_num(getattr(data, quantity)))
    return quantity

def process_file(filename, settings):

    settings = full_settings(settings)

    # statistical test for visually-evoked-responses
    stat_test_props=dict(interval_pre=settings['baseline_window'],
                         interval_post=settings['response_window'],
                         test=settings['stat_test'],
                         sign=settings['stat_sign'])

    print('    analyzing file: %s, %s  [...] ' % (filename, settings_name(settings)))
    data = Data(filename, verbose=False)
    quantity = build_signal(data, settings)
    os.makedirs(temp_folder, exist_ok=True)

    quantities = [quantity]
    if 'Running-Speed' in data.nwbfile.acquisition:
        quantities += ['running']

    if data.nROIs<max(settings['min_ROIs'], 1):
        print('      [x] --> excluded, n=%i ROIs ' % data.nROIs)
        with open(excluded_file(filename, settings), 'w') as f:
            f.write('%i' % data.nROIs)
        # remove the responses of this file saved with former default settings
        for fn in [plasticity_file(filename, settings)]+\
                        [temp_file(protocol, filename, settings) for protocol in PROTOCOLS]:
            if os.path.isfile(fn):
                os.remove(fn)

    else:

        # episodes of all protocols, for the plasticity file
        Plasticity = {key:[] for key in ['t_onset', 'protocol', 'angle', 'contrast',
                                         'resp', 'running', 'evoked']}
        significant_any = np.zeros(data.nROIs, dtype=bool) # in any condition of any protocol

        for p, protocol in enumerate(PROTOCOLS):

            # process episodes
            Episodes = EpisodeData(data, 
                                    quantities=quantities,
                                    protocol_name=protocol,
                                    verbose=debug,
                                    dt_sampling=20)

            evoked = getattr(Episodes, quantity) # episodes x ROIs x time

            for key in ['response_window', 'baseline_window']:
                # (one time step of tolerance at the edges)
                if settings[key][0]<Episodes.t[0]-0.05 or settings[key][1]>Episodes.t[-1]+0.05:
                    raise ValueError('"%s"=%s is not within the episodes: [%.2f,%.2f]s' %\
                                        (key, settings[key], Episodes.t[0], Episodes.t[-1]))

            significant = []
            for r in range(data.nROIs):
                    cell_resp = Episodes.pre_post_statistics(stat_test_props=stat_test_props,
                                                             response_significance_threshold=\
                                                                settings['stat_threshold'],
                                                             response_args=dict(quantity=quantity,
                                                                                index=r),
                                                            verbose=debug)
                    significant.append(cell_resp['significant'])

            stim_cond = (Episodes.t>0) & (Episodes.t<Episodes.time_duration[0])
            Response = {
                    't':Episodes.t,
                    'evoked':evoked,
                    'running':(Episodes.running[:,stim_cond].mean(axis=1)\
                        if 'running' in quantities else np.zeros(evoked.shape[0])),
                    'significant':np.array(significant, dtype=bool),
                    'nROIs_original': data.original_nROIs,
                    'nROIs_final': data.nROIs,
                    'subject':data.nwbfile.subject.subject_id,
                    'settings':settings,
            }

            fn = temp_file(protocol, filename, settings)
            np.save(fn, Response)
            print('      [v] --> %s - included, n=%i ROIs ' % (protocol, data.nROIs))
            print('                ', fn)

            # response of each ROI in each episode
            significant_any |= np.any(Response['significant'], axis=1)
            resp_cond, base_cond = [(Episodes.t>=settings[key][0]) & (Episodes.t<settings[key][1])\
                                        for key in ['response_window', 'baseline_window']]
            nEp = evoked.shape[0]
            Plasticity['t_onset'].append(Episodes.time_start_realigned)
            Plasticity['protocol'].append(p*np.ones(nEp, dtype=int))
            Plasticity['angle'].append(Episodes.angle)
            Plasticity['contrast'].append(Episodes.contrast)
            Plasticity['resp'].append(evoked[:,:,resp_cond].mean(axis=2)-\
                                      evoked[:,:,base_cond].mean(axis=2)) # episodes x ROIs
            Plasticity['running'].append(Response['running'])
            Plasticity['evoked'].append(evoked) # episodes x ROIs x time

        # all protocols together, in time order
        order = np.argsort(np.concatenate(Plasticity['t_onset']))
        for key in Plasticity:
            Plasticity[key] = np.concatenate(Plasticity[key])[order]
        # population evoked trace of each episode (responsive ROIs only: small file)
        Plasticity['evoked'] = Plasticity['evoked'][:,significant_any,:].mean(axis=1)\
                    if np.sum(significant_any)>0 else Plasticity['evoked'].mean(axis=1)
        Plasticity['t'] = Episodes.t
        Plasticity['significant'] = significant_any
        Plasticity['nROIs_original'] = data.original_nROIs
        Plasticity['nROIs_final'] = data.nROIs
        Plasticity['subject'] = data.nwbfile.subject.subject_id
        Plasticity['settings'] = settings

        fn = plasticity_file(filename, settings)
        np.save(fn, Plasticity)
        if os.path.isfile(excluded_file(filename, settings)):
            os.remove(excluded_file(filename, settings)) # not excluded anymore
        print('      [v] --> all protocols, %i episodes (%i responsive ROIs) ' % (\
                len(order), np.sum(significant_any)))
        print('                ', fn)

    data.io.close()

# process_file(dataset['files'][0], SETTINGS[0])
# %%

# only the missing files are processed, True: process everything again
recompute = False

for settings in SETTINGS:
    for i, f in enumerate(dataset['files']):
        if recompute or not is_processed(f, settings):
            print(dataset['viruses'][i])
            process_file(f, settings)

# %%
# check running (does not depend on the signal, only on the included files)
settings = SETTINGS[0]
RUNNING_THRESHOLD = 0.1
running = {}
summary = {}

fig, ax = pt.figure(ax_scale=(1.,1.2))
viruses_sorted = sort_viruses_by_order(np.unique(dataset['viruses']))
for v, virus in enumerate(viruses_sorted):
    running[virus] = []
    summary[virus] = {}
    virus_cond = (virus==dataset['viruses'])

    for protocol in PROTOCOLS:
        summary[virus][protocol] = {'frac_running':[]}
        for filename in dataset['files'][virus_cond]:
            responses = load_response(protocol, filename, settings)
            if responses is not None:
                run_ep = responses['running'].flatten()>RUNNING_THRESHOLD
                running[virus].append(
                    100.*np.sum(run_ep)/len(run_ep)
                )
    print(v, np.mean(running[virus]))

    ax.bar([v],
           [np.mean(running[virus])],
           yerr=[stats.sem(running[virus])],
           color=get_virus_color(virus), label=virus)

pt.set_plot(ax, xticks=[], ylabel='% running ep. ')
ax.legend(loc=(1,1))

# %%
# quick look: responsive ROIs of one file
filename = dataset['files'][0]

for settings in SETTINGS:
    if load_response(PROTOCOLS[0], filename, settings) is None:
        continue # excluded file
    fig, AX = pt.figure(axes=(3,1), )
    for ax, protocol in zip(AX, PROTOCOLS):
        responses = load_response(protocol, filename, settings)
        if responses is not None:
            significant = np.sum(responses['significant'], axis=1)>0
            ax.plot(responses['t'], responses['evoked'][:,significant,:].mean(axis=(0,1)))
    pt.set_common_ylims(AX)
    pt.annotate(AX[0], settings_name(settings), (0,1))

# %%
from scipy.ndimage import convolve1d

def smooth_forward(x, sd):
    """
    one-sided (causal) Gaussian smoothing, "sd" in samples:
        each point is averaged with the previous points only, so that a response
        spreads towards later times, never before its onset (but its peak is slightly delayed)
    """
    if sd<=0:
        return x
    n = int(np.ceil(4*sd))
    kernel = np.zeros(2*n+1) # centered on the current point
    kernel[n:] = np.exp(-np.arange(n+1)**2/2./sd**2) # weights of the points 0, 1, ..., n before
    return convolve1d(x, kernel/kernel.sum(), mode='nearest')

def build_summary(settings,
                  over='sessions',
                  smoothing=7, # samples (of 20ms), towards later times only
                  responsive_only=True): # responses (of sessions and ROIs): only the ROIs with a
                                         #   significant positive response (>=1 orientation) at
                                         #   full contrast (same ROIs at all contrasts)

    summary = {'over':over, 'responsive_only':responsive_only, 'settings':full_settings(settings)}
    print(settings_name(settings))
    viruses_sorted = sort_viruses_by_order(np.unique(dataset['viruses']))
    for v, virus in enumerate(viruses_sorted):

        print(' - %s:' % virus)
        summary[virus] = {}
        virus_cond = (virus==dataset['viruses'])

        #
        protocol='contrast-sensitivity' 
        summary[virus][protocol] = {'frac_resp':[]}
        for filename in dataset['files'][virus_cond]:
            responses = load_response(protocol, filename, settings)
            if responses is not None:
                significant = responses['significant']
                summary[virus][protocol]['frac_resp'].append(
                    100.*np.sum(significant, axis=0)/significant.shape[0]
                )
        summary[virus][protocol]['frac_resp'] =\
                np.array(summary[virus][protocol]['frac_resp'])


        # ROIs included in the responses, for each file
        included = {}
        for filename in dataset['files'][virus_cond]:
            responses = load_response('tuning-high-contrast', filename, settings)
            if responses is not None:
                responsive = np.any(responses['significant'], axis=1)
                if not responsive_only:
                    included[filename] = np.ones(len(responsive), dtype=bool)
                elif np.sum(responsive)>0:
                    included[filename] = responsive
                else:
                    print('      [x] responses not included, no responsive ROI: %s' % os.path.basename(filename))
        summary[virus]['files'] = list(included)

        for protocol in ['tuning-low-contrast', 
                         'tuning-mid-contrast',
                         'tuning-high-contrast']:
            summary[virus][protocol] = {
                'frac_resp':[], 
                'resp':[],
                'resp_sessions':[], # average of each session, also if over ROIs
                'nROIs':[]} # number of ROIs in the average of each session


            for filename in dataset['files'][virus_cond]:
                responses = load_response(protocol, filename, settings)
                if responses is not None:
                    summary['t'] = responses['t']
                    significant = np.sum(responses['significant'], axis=1)
                    summary[virus][protocol]['frac_resp'].append(
                        100.*np.sum(significant>0)/len(significant)
                    )
                    if filename not in included:
                        continue
                    session_resp = smooth_forward(
                                responses['evoked'][:,included[filename],:].mean(axis=(0,1)), smoothing)
                    summary[virus][protocol]['resp_sessions'].append(session_resp)
                    summary[virus][protocol]['nROIs'].append(np.sum(included[filename]))
                    if summary['over']=='sessions':
                        summary[virus][protocol]['resp'].append(session_resp)
                    elif summary['over']=='ROIs':
                        for roi in np.flatnonzero(included[filename]):
                            summary[virus][protocol]['resp'].append(
                                smooth_forward(
                                    responses['evoked'][:,roi,:].mean(axis=0),
                                    smoothing))
                    else:
                        print('choose between ROIs and sessions')

            summary[virus][protocol]['resp_sessions'] =\
                    np.array(summary[virus][protocol]['resp_sessions'])
            summary[virus][protocol]['resp'] =\
                    np.array(summary[virus][protocol]['resp'])
            summary[virus][protocol]['frac_resp'] =\
                    np.array(summary[virus][protocol]['frac_resp'])
    # ==remove temp folder here==

    return summary

SUMMARY = {} # over sessions, for each settings
for settings in SETTINGS:
    summary = build_summary(settings, 'sessions')
    N = [len(summary[virus]['contrast-sensitivity']['frac_resp'])\
                    for virus in np.unique(dataset['viruses'])]
    if min(N)>1:
        SUMMARY[settings_name(settings)] = summary
    else:
        print('  [!!] %s not shown, not enough sessions: N=%s' % (settings_name(settings), N))

# %%

from scipy import stats

def contrast_sensitivity_fig(summary):

    fig, ax = pt.figure(ax_scale=(1.4,1.1), right=11)
    inset = pt.inset(ax, [1.4, 0., 0.3, 1.])
    inset2 = pt.inset(ax, [2.2, 0., 0.3, 1.])
    contrast = np.linspace(0.05, 1., 8)
    viruses = sort_viruses_by_order(np.unique(dataset['viruses']))
    protocol = 'contrast-sensitivity'
    slopes, means = {}, {}
    for v, virus in enumerate(viruses):
        slopes[virus] = []
        for c in range(len(contrast)):
            ax.bar([.04*v+contrast[c]],
                [np.mean(summary[virus][protocol]['frac_resp'][:,c])],
                yerr=[stats.sem(summary[virus][protocol]['frac_resp'][:,c])],
                color=get_virus_color(virus), width=.06)
        resp = summary[virus][protocol]['frac_resp']
        for r in range(resp.shape[0]):
            slopes[virus].append(np.polyfit(contrast, resp[r,:], 1)[0])
        means[virus] = np.mean(resp, axis=1) # over contrasts, one value per session

        # pt.violin(slopes[virus], x=[v],
        #            color=get_virus_color(virus), ax=inset)
        pt.scatter([v], [np.mean(slopes[virus])], 
                   sy=[stats.sem(slopes[virus])],
                   color=get_virus_color(virus), ax=inset)
        pt.scatter([v], [np.mean(means[virus])], 
                   sy=[stats.sem(means[virus])],
                   color=get_virus_color(virus), ax=inset2)

    inset.annotate(
        pt.from_pval_to_star(
            stats.ttest_ind(slopes[viruses[0]],
                   slopes[viruses[1]]).pvalue),
                   (0.5,inset.get_ylim()[1]), ha='center')
    inset2.annotate(
        pt.from_pval_to_star(
            stats.ttest_ind(means[viruses[0]],
                            means[viruses[1]]).pvalue),
                   (0.5,inset2.get_ylim()[1]), ha='center')

    pt.set_plot(inset,
                xticks=[], xlim=[-0.5,1.5],
                ylabel='slope\n(%resp./contr.)')
    pt.set_plot(inset2,
                xticks=[], xlim=[-0.5,1.5],
                ylabel='mean %resp.')
    pt.set_plot(ax,
                xticks=[contrast[0], 1],
                xticks_labels=['5%', '100%'],
                xlabel='contrast', ylabel='% responsive')
    pt.annotate(ax, settings_name(summary['settings']), (0,1.1))

    return fig, ax

for summary in SUMMARY.values():
    contrast_sensitivity_fig(summary)

# %%
from scipy import stats

from scipy.optimize import curve_fit

def find_peak(t, resp, peak_window):
    """
    index of the max of the response within peak_window
        None if it is not a peak (max at the edges of the window)
    """
    in_peak = np.flatnonzero((t>=peak_window[0]) & (t<=peak_window[1]))
    i0 = in_peak[np.argmax(resp[in_peak])]
    return None if i0 in [in_peak[0], in_peak[-1]] else i0

def median_peak_time(summary, peak_window):
    """ median of the peak times over all sessions, viruses and contrasts """
    peaks = [find_peak(summary['t'], resp, peak_window)\
                for virus in np.unique(dataset['viruses'])\
                    for protocol in PROTOCOLS[:3]\
                        for resp in summary[virus][protocol]['resp_sessions']]
    return np.median([summary['t'][i] for i in peaks if i is not None])

MAX_TAU = 1. # (s) upper bound of the decay time constant in the fits

def fit_decay(t, resp, peak_window, decay_duration, t_start=None):
    """
    exponential decay of a (baseline-subtracted) response, from its start to the min:
        - start: "t_start", the same time for all responses
                 or, if None, the max of the response within peak_window (it has to be a peak)
        - min: within the "decay_duration" following the start
        - fit between the two: min + (start-min) * exp(-(t-t_start)/tau), tau is the only free parameter
    with "t_start", tau quantifies how long the response lasts from that time: it also depends on
        the peak time, and it is at the upper bound (MAX_TAU) if the response does not decay yet
        --> to be compared with medians and rank tests
    returns None if the fit is not possible
    """
    i0 = find_peak(t, resp, peak_window) if t_start is None else np.argmin(np.abs(t-t_start))
    if i0 is None:
        return None
    after = np.flatnonzero((t>=t[i0]) & (t<=t[i0]+decay_duration))
    i1 = after[np.argmin(resp[after])]
    if i1-i0<3 or resp[i0]<=0:
        return None
    rStart, rMin = resp[i0], resp[i1]
    decay = lambda x, tau: rMin+(rStart-rMin)*np.exp(-x/tau)
    x = t[i0:i1+1]-t[i0]
    try:
        tau = curve_fit(decay, x, resp[i0:i1+1], p0=[0.3], bounds=(0.01, MAX_TAU))[0][0]
    except RuntimeError:
        return None
    return {'tau':tau, 'start':rStart, 'min':rMin, 't_start':t[i0], 'x':x, 'fit':decay(x, tau)}

def peaks_and_decays(t, resp, over, peak_window, decay_duration, t_start=None, n_bootstrap=200):
    """
    peak and decay time constant of the responses (sessions or ROIs x time)
        over sessions: from the max and the fit of each session
        over ROIs (single ROIs are too noisy to be fitted): peak of each ROI taken at the time
              of the max of the average, tau: fits of averages over resampled ROIs (bootstrap)
    returns the peaks, the taus, and the fit of the average response
    """
    average = fit_decay(t, resp.mean(axis=0), peak_window, decay_duration, t_start)
    in_peak = (t>=peak_window[0]) & (t<=peak_window[1])
    if over=='sessions':
        peaks = resp[:,in_peak].max(axis=1)
        fits = [fit_decay(t, r, peak_window, decay_duration, t_start) for r in resp]
    else:
        peaks = resp[:,in_peak][:,np.argmax(resp[:,in_peak].mean(axis=0))]
        rng = np.random.default_rng(0)
        fits = [fit_decay(t, resp[rng.integers(0, len(resp), len(resp))].mean(axis=0),
                          peak_window, decay_duration, t_start) for _ in range(n_bootstrap)]
    return peaks, np.array([fit['tau'] for fit in fits if fit is not None]), average

def make_fig(summary,
        peak_window = [0.1, 1.], # (s) where to find the max of the response
        decay_duration = 0.7,    # (s) after the start, for the fit of the decay
        fit_start = 'median',    # 'median': the median of all peak times (same start for all)
                                 # 'max': the max of each response
        inset_lims = [0.1,1.1],
        baseline_window = [-0.7,-0.2]):

    scale, label = scale_and_label(summary['settings'])

    t_start = median_peak_time(summary, peak_window) if fit_start=='median' else None
    t0 = 0 if t_start is None else t_start # start of the time axis of the decay insets

    fig, AX = pt.figure(axes=(3,1), 
                        wspace=9.,
                        ax_scale=(0.8,1.1), right=20, top=3)

    baseline_cond = (summary['t']>baseline_window[0]) &\
            (summary['t']<baseline_window[1])

    viruses = sort_viruses_by_order(np.unique(dataset['viruses']))
    insets = [] 
    peak_insets = [pt.inset(ax, [2., 0., 0.35, 1.]) for ax in AX]
    decay_insets = [pt.inset(ax, [3.05, 0., 0.9, 1.]) for ax in AX]
    peaks, taus = {}, {}
    for v, virus in enumerate(viruses):
        for p, protocol in enumerate(PROTOCOLS[:3]):
            baseline =\
                np.mean(summary[virus][protocol]['resp'][:,baseline_cond], axis=1)
            # remove baseline
            resp = (summary[virus][protocol]['resp'].T-baseline.T).T
            # pt.plot(summary['t'], np.mean((resp_mB.T/norm.T).T, axis=0),
            pt.plot(summary['t'], scale*np.mean(resp, axis=0),
                sy=scale*stats.sem(resp, axis=0),
                color=get_virus_color(virus), ax=AX[p])
            # normalize
            if v==0:
                insets.append(pt.inset(AX[p], [0.6,0.55,0.7,0.6]))

            norm = np.max(resp.mean(axis=0))
            pt.plot(summary['t'], np.mean(resp/norm, axis=0),
                sy=stats.sem(resp/norm, axis=0),
                color=get_virus_color(virus), ax=insets[p])

            # peak and decay
            color = get_virus_color(virus)
            peaks[(v,p)], taus[(v,p)], average =\
                peaks_and_decays(summary['t'], resp, summary['over'],
                                 peak_window, decay_duration, t_start)
            pt.scatter([v], [scale*np.mean(peaks[(v,p)])],
                       sy=[scale*stats.sem(peaks[(v,p)])],
                       color=color, ax=peak_insets[p])
            if average is not None:
                # normalized to the start, the dashed line is the fit of the average
                cond = (summary['t']>=average['t_start']) &\
                            (summary['t']<=average['t_start']+decay_duration)
                decay_insets[p].plot(t0+summary['t'][cond]-average['t_start'],
                                     np.mean(resp, axis=0)[cond]/average['start'],
                                     color=color, lw=2, alpha=0.4)
                decay_insets[p].plot(t0+average['x'], average['fit']/average['start'],
                                     '--', color=color, lw=1)
                # sessions: mean +/- s.e.m. (median if same start for all, see fit_decay),
                # ROIs: mean +/- s.d. of the bootstrap
                tau = taus[(v,p)]
                error = stats.sem(tau) if summary['over']=='sessions' else np.std(tau)
                if summary['over']=='sessions' and t_start is not None:
                    text = 'med.$\\tau$=%.2fs' % np.median(tau)
                else:
                    text = '$\\tau$=%.2f$\\pm$%.2fs' % (np.mean(tau), error)
                pt.annotate(decay_insets[p], v*'\n'+text,
                            (1.05,1.), va='top', color=color)

    for p, contrast in enumerate(['20%', '50%', '100%']):
        if summary['over']=='sessions' and len(viruses)==2:
            # (not over ROIs: they are not independent within a session)
            pvals = [stats.ttest_ind(x[(0,p)], x[(1,p)]).pvalue for x in [peaks, taus]]
            if t_start is not None:
                pvals[1] = stats.mannwhitneyu(taus[(0,p)], taus[(1,p)]).pvalue
                print('  c=%s, tau from t=%.2fs, medians: %s' % (contrast, t_start,
                        ' vs '.join(['%.3fs (N=%i)' % (np.median(taus[(v,p)]), len(taus[(v,p)])) for v in range(2)])))
            for ax, pval in zip([peak_insets[p], decay_insets[p]], pvals):
                pt.annotate(ax, pt.from_pval_to_star(pval), (0.5,1.), ha='center')
            print('  c=%s, over sessions:' % contrast)
            for x, k, unit, pval in zip([peaks, taus], [scale, 1], ['peak', 'tau (s)'], pvals):
                print('     %-8s %s   p=%.3f' % (unit, ' vs '.join(['%.3g +/- %.2g (N=%i)' %\
                        (k*np.mean(x[(v,p)]), k*stats.sem(x[(v,p)]), len(x[(v,p)]))\
                                for v in range(2)]), pval))
        pt.set_plot(peak_insets[p], xticks=[], xlim=[-0.5,1.5],
                    ylabel=('peak' if p==0 else ''))
        pt.set_plot(decay_insets[p], xlabel=('time from\nmax (s)' if t_start is None else 'time (s)'),
                    ylabel=('norm. resp.' if p==0 else ''),
                    xticks=[t0, t0+decay_duration], xlim=[t0, t0+decay_duration],
                    xticks_labels=['%.2g' % t0, '%.2g' % (t0+decay_duration)])
    top = max([scale*(np.mean(x)+stats.sem(x)) for x in peaks.values()])
    for ax in peak_insets:
        ax.set_ylim([0, 1.1*top])
    pt.set_common_ylims(decay_insets)

    pt.set_common_xlims(AX, lims=[-1.5,4])
    pt.set_common_ylims(AX)

    for ax in insets:
        ax.plot(inset_lims, [0,0], ':', lw=0.4, color='white')
        ax.annotate('0', (inset_lims[0], 0), ha='right', va='center')
        ax.plot(inset_lims, [1,1], ':', lw=0.4, color='white')
        ax.annotate('1', (inset_lims[0], 1), ha='right', va='center')
        ax.plot(inset_lims[0]+np.zeros(2), [0,1], '-', color='white')
        ax.plot(inset_lims[1]-np.arange(2)*0.3, [-0.1,-0.1], '-', color='white')
        ax.annotate('0.3s', (inset_lims[1], -0.2), ha='right', va='top')
        ax.axis('off')
    pt.set_common_ylims(insets)
    pt.set_common_xlims(insets, inset_lims)

    for v, virus in enumerate(viruses):
        if summary['over']=='sessions':
            averaging = '(N=%i sessions)' % summary[virus]['tuning-low-contrast']['resp'].shape[0]
        elif summary['over']=='ROIs':
            averaging = '(n=%i ROIs)' % summary[virus]['tuning-low-contrast']['resp'].shape[0]
        pt.annotate(decay_insets[-1], 2*v*'\n'+virus+ '\n%s' % averaging, 
                (2.6,1.), va='top', color=get_virus_color(virus))

    for ax, title in zip(AX, ['20%', '50%', '100%']):
        pt.set_plot(ax, 
                    yticks_labels=([] if ax!=AX[0] else None),
                    ylabel=(label+'     ' if ax==AX[0] else ''),
                    xlabel='time (s)')
        pt.annotate(ax, 'c=%s' % title, (0,1), ha='center')
    pt.annotate(AX[0], settings_name(summary['settings']), (0,1.25))

    return fig, AX

def peaks_and_decays_ROIs(t, resp, peak_window, decay_duration, t_start):
    """
    peak level, peak time (s) and decay time (s) of each ROI, NaN when not defined:
        - peak time: max at the edge of peak_window (not a peak)
        - decay time: no positive response at t_start, or no decay to fit (see fit_decay)
    """
    in_peak = (t>=peak_window[0]) & (t<=peak_window[1])
    peaks = [find_peak(t, r, peak_window) for r in resp]
    fits = [fit_decay(t, r, peak_window, decay_duration, t_start) for r in resp]
    return {'peak level':resp[:,in_peak].max(axis=1),
            'peak time':np.array([np.nan if i is None else t[i] for i in peaks]),
            'decay time':np.array([np.nan if fit is None else fit['tau'] for fit in fits])}

def violin(ax, x, values, color, percentiles=[20,80], width=0.95):
    """
    violin of the values between the "percentiles", with the median (of all values)
    """
    low, high = np.percentile(values, percentiles)
    shown = values[(values>=low) & (values<=high)]
    body = ax.violinplot(shown, positions=[x], widths=width, showextrema=False)['bodies'][0]
    body.set(facecolor=color, edgecolor='none', alpha=0.5)
    ax.plot([x-width/3., x+width/3.], np.median(values)*np.ones(2), '-', color=color, lw=1.5)

def make_ROI_fig(summary, # built with over='ROIs'
        peak_window = [0.1, 1.], # (s) where to find the max of the response
        decay_duration = 0.7,    # (s) after the start, for the fit of the decay
        violin_percentiles = [20, 80], # range shown, the tests are over all values
        zoom_lims = [0.1,1.1],   # (s) zoom on the responses normalized to their peak
        baseline_window = [-0.7,-0.2]):
    """
    (responsive ROIs only by default, see "responsive_only" in build_summary)
    time traces at the 3 contrasts (inset: normalized to the peak), then the violin plots over ROIs of:
        the peak level, the peak time and the decay time (from the median peak time)
    statistics: Mann-Whitney tests over ROIs
        [!!] ROIs are taken as independent, though those of a session are correlated
              --> p-values are too small, see the tests over sessions in make_fig
    """
    t = summary['t']
    scale, label = scale_and_label(summary['settings'])
    t_start = median_peak_time(summary, peak_window) # same start for all
    baseline_cond = (t>baseline_window[0]) & (t<baseline_window[1])
    viruses = sort_viruses_by_order(np.unique(dataset['viruses']))
    contrasts = ['20%', '50%', '100%']

    fig, AX = pt.figure(axes=(3,1), wspace=0.3, ax_scale=(1.05,1.3), right=19, top=3)
    insets = {key:pt.inset(AX[-1], [1.55+1.35*i, 0., 0.68, 1.])\
                for i, key in enumerate(['peak level', 'peak time', 'decay time'])}
    zooms = [pt.inset(ax, [0.56,0.5,0.42,0.42]) for ax in AX]

    values = {key:{} for key in insets}
    for v, virus in enumerate(viruses):
        for p, protocol in enumerate(PROTOCOLS[:3]):
            resp = summary[virus][protocol]['resp']
            resp = resp-resp[:,baseline_cond].mean(axis=1)[:,None]
            pt.plot(t, scale*np.mean(resp, axis=0), sy=scale*stats.sem(resp, axis=0),
                    color=get_virus_color(virus), ax=AX[p])
            norm = np.max(np.mean(resp, axis=0))
            pt.plot(t, np.mean(resp, axis=0)/norm, sy=stats.sem(resp, axis=0)/norm,
                    color=get_virus_color(virus), ax=zooms[p])
            quantities = peaks_and_decays_ROIs(t, resp, peak_window, decay_duration, t_start)
            for key, x in quantities.items():
                values[key][(v,p)] = (scale if key=='peak level' else 1)*x[np.isfinite(x)]

    print(' - %s, over ROIs, median [quartiles], Mann-Whitney tests:' % settings_name(summary['settings']))
    for key, ax in insets.items():
        for p, contrast in enumerate(contrasts):
            for v, virus in enumerate(viruses):
                violin(ax, 3*p+v, values[key][(v,p)], get_virus_color(virus), violin_percentiles)
            if len(viruses)==2:
                pval = stats.mannwhitneyu(values[key][(0,p)], values[key][(1,p)]).pvalue
                pt.annotate(ax, pt.from_pval_to_star(pval), (3*p+0.5, 1.02),
                            xycoords=ax.get_xaxis_transform(), ha='center')
                print('     %-10s c=%-4s  %s   p=%.1e' % (key, contrast, ' vs '.join(
                    ['%.3g [%.3g-%.3g] (n=%i)' % (*np.percentile(values[key][(v,p)], [50,25,75]),
                                                  len(values[key][(v,p)])) for v in range(2)]), pval))
        pt.set_plot(ax, xticks=0.5+3*np.arange(3), xlim=[-0.8,7.8],
                    xticks_labels=[c.replace('%','') for c in contrasts], xlabel='contrast (%)',
                    ylabel={'peak level':'peak level'+label[label.rindex(' ('):], 'peak time':'peak time (s)',
                            'decay time':'decay time (s)'}[key])

    for ax in zooms:
        for y in [0,1]:
            ax.plot(zoom_lims, [y,y], ':', lw=0.4, color='white')
            ax.annotate('%i' % y, (zoom_lims[0], y), ha='right', va='center')
        ax.plot(zoom_lims[0]*np.ones(2), [0,1], '-', color='white')
        ax.plot(zoom_lims[1]-np.arange(2)*0.3, [-0.1,-0.1], '-', color='white')
        ax.annotate('0.3s', (zoom_lims[1], -0.15), ha='right', va='top')
        ax.axis('off')
    pt.set_common_xlims(zooms, zoom_lims)
    pt.set_common_ylims(zooms)

    pt.set_common_xlims(AX, lims=[-1.5,4])
    pt.set_common_ylims(AX)
    for ax, contrast in zip(AX, contrasts):
        pt.set_plot(ax, ['left','bottom'] if ax==AX[0] else ['bottom'],
                    ylabel=(label if ax==AX[0] else ''), xlabel='time (s)',
                    xlim=[-1.5,4], xticks=[0,2,4], ylim=AX[0].get_ylim())
        pt.annotate(ax, 'c=%s' % contrast, (0.5,1.02), ha='center')
    for v, virus in enumerate(viruses):
        pt.annotate(insets['decay time'],
                    3*v*'\n'+'%s\n(n=%s %sROIs)' % (virus,
                        '/'.join(['%i' % n for n in dict.fromkeys( # one value if the same at all contrasts
                            [len(summary[virus][protocol]['resp']) for protocol in PROTOCOLS[:3]])]),
                        'responsive ' if summary['responsive_only'] else ''),
                    (1.1,1.), va='top', color=get_virus_color(virus))
    pt.annotate(AX[0], settings_name(summary['settings']), (0,1.25))

    return fig, AX

for summary in SUMMARY.values():
    make_fig(summary)
    make_ROI_fig(build_summary(summary['settings'], 'ROIs'))

# %%
from scipy import stats

def tuning_fig(summary):

    fig, ax = pt.figure(ax_scale=(1.3,1.1), right=10)
    inset = pt.inset(ax, [1.6, 0., 0.3, 1.])
    inset2 = pt.inset(ax, [2.4, 0., 0.3, 1.])

    viruses = sort_viruses_by_order(np.unique(dataset['viruses']))
    contrasts = [20, 50, 100] # tuning-low/mid/high-contrast
    slopes, means = {}, {}
    for v, virus in enumerate(viruses):
        slopes[virus] = [
            np.polyfit(contrasts, 
            [summary[virus][protocol]['frac_resp'][n] for protocol in PROTOCOLS[:3]], 1)[0]
            for n in range(summary[virus][PROTOCOLS[0]]['frac_resp'].shape[0])]
        means[virus] = [
            np.mean([summary[virus][protocol]['frac_resp'][n] for protocol in PROTOCOLS[:3]])\
                for n in range(summary[virus][PROTOCOLS[0]]['frac_resp'].shape[0])]
        for p, protocol in enumerate(PROTOCOLS[:3]):
            ax.bar([v+3*p],
                [np.mean(summary[virus][protocol]['frac_resp'])],
                yerr=[stats.sem(summary[virus][protocol]['frac_resp'])],
                color=get_virus_color(virus))
    
        pt.scatter([v], [np.mean(slopes[virus])], 
                   sy=[stats.sem(slopes[virus])],
                   color=get_virus_color(virus), ax=inset)
        pt.scatter([v], [np.mean(means[virus])], 
                   sy=[stats.sem(means[virus])],
                   color=get_virus_color(virus), ax=inset2)

    inset.annotate(
        pt.from_pval_to_star(
            stats.ttest_ind(slopes[viruses[0]],
                            slopes[viruses[1]]).pvalue),
                   (0.5,inset.get_ylim()[1]), ha='center')
    inset2.annotate(
        pt.from_pval_to_star(
            stats.ttest_ind(means[viruses[0]],
                            means[viruses[1]]).pvalue),
                   (0.5,inset2.get_ylim()[1]), ha='center')

    pt.set_plot(inset, xticks=[], xlim=[-0.5,1.5],
                ylabel='slope\n(%resp./contr.)')
    pt.set_plot(inset2, xticks=[], xlim=[-0.5,1.5],
                ylabel='mean %resp.')

    ylim = ax.get_ylim()
    for p, protocol in enumerate(PROTOCOLS[:3]):
        pt.annotate(ax,
            pt.from_pval_to_star(
                stats.ttest_ind(
                    *[summary[virus][protocol]['frac_resp'] for virus in viruses]
                    ).pvalue), (0.5+3*p, ylim[1]), ha='center', xycoords='data')
    for v, virus in enumerate(viruses):
        if summary['over']=='sessions':
            averaging = '(N=%i sessions)' % summary[virus]['tuning-low-contrast']['resp'].shape[0]
        elif summary['over']=='ROIs':
            averaging = '(n=%i ROIs)' % summary[virus]['tuning-low-contrast']['resp'].shape[0]

        pt.annotate(inset2, 2*v*'\n'+virus+ '\n%s' % averaging, 
                (1,1), va='top', color=get_virus_color(virus))

    pt.set_plot(ax,
                xticks=0.5+np.arange(3)*3,
                xticks_labels=['20%', '50%', '100%'],
                xlabel='contrast', ylabel='% responsive')
    pt.annotate(ax, settings_name(summary['settings']), (0,1.2))

    return fig, ax

for summary in SUMMARY.values():
    tuning_fig(summary)
