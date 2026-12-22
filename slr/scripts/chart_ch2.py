import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

fig, axs = plt.subplots(1, 3, figsize=(11.5, 3.6), gridspec_kw={'width_ratios': [1.35, 1, 1]})
BL, OR, GR = '#2e86c1', '#e67e22', '#7f8c8d'

ax = axs[0]
rows = [('New-member onboarding\n2.8 d to ~1 d', 64), ('Mean time to recovery\n2.5 h to 30 min', 80),
        ('Configuration drift incidents\n15 to 2', 87), ('Rollback duration\n~1 h to ~5 min', 92), ('Pull request review\n45 min to ~1 min', 98)]
b = ax.barh([r[0] for r in rows], [r[1] for r in rows], color=BL)
for r, (_, v) in zip(b, rows):
    ax.text(v + 1.5, r.get_y() + r.get_height() / 2, '-%d%%' % v, va='center', fontsize=8)
ax.set_xlim(0, 118); ax.set_xlabel('Reduction after adopting GitOps with ArgoCD (%)', fontsize=8)
ax.set_title('(a) Georgian company [51]', fontsize=9, loc='left')
ax.tick_params(axis='y', labelsize=7.5); ax.tick_params(axis='x', labelsize=8)

def ranges(ax, data, title, xlabel, xmax, log=False):
    names = [d[0] for d in data][::-1]; cols = {'ArgoCD': BL, 'FluxCD': OR, 'ConfigSync': GR}
    for i, (n, lo, hi) in enumerate(data[::-1]):
        ax.barh(i, hi - lo, left=lo, color=cols[n], height=0.5)
        ax.text(hi + xmax * 0.02, i, '%g-%g' % (lo, hi), va='center', fontsize=8)
    ax.set_yticks(range(len(names))); ax.set_yticklabels(names, fontsize=8)
    ax.set_xlim(0, xmax); ax.set_xlabel(xlabel, fontsize=8); ax.set_title(title, fontsize=9, loc='left'); ax.tick_params(axis='x', labelsize=8)

ranges(axs[1], [('ArgoCD', 0.5, 0.8), ('FluxCD', 0.5, 5), ('ConfigSync', 0.8, 8)], '(b) Reconciliation, single app [41]', 'Range of median trecon (s)', 10.5)
ranges(axs[2], [('ArgoCD', 150, 750), ('FluxCD', 1, 250), ('ConfigSync', 120, 1900)], '(c) CPU use, multi-app [41]', 'Range of median CPU (millicore)', 2400)
for a in axs:
    a.spines[['top', 'right']].set_visible(False); a.grid(axis='x', alpha=.25); a.set_axisbelow(True)
fig.tight_layout()
fig.savefig('fig_ch2_cases.png', dpi=250)
