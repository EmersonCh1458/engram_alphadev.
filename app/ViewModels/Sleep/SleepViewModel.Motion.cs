using System.Diagnostics;
using Engram.App.Services;

namespace Engram.App.ViewModels;

/// <summary>
/// 裁决的签名时刻（DESIGN §8）：被裁决的行左移淡出，待裁决计数滚到新值。
/// 两段节拍都从视图模型推进，因为 XAML 里不许出现时长（MotionTests 会扫全站），
/// 而 MotionPlan 是共享外壳代码、不归这一页改。
/// </summary>
public partial class SleepViewModel
{
    // §8 只给睡眠裁决这一次签名时刻 180ms（行飞离）与 200ms（计数滚动），
    // 全站任何时长不超过 240ms。
    internal static readonly TimeSpan DecisionExitDuration = TimeSpan.FromMilliseconds(180);
    internal static readonly TimeSpan DecisionCountRollDuration = TimeSpan.FromMilliseconds(200);

    private const double DecisionExitDistance = 8;
    private static readonly TimeSpan Frame = TimeSpan.FromMilliseconds(16);

    private int _countValue;
    private int _countRollGeneration;

    /// <summary>
    /// 裁决落定后置位：下一次服务端重读把计数滚到新值，而不是瞬移。普通刷新
    /// 不滚——首屏从 0 爬上来只是噪音，不是签名时刻。
    /// </summary>
    internal bool RollCountOnNextLoad { get; set; }

    /// <summary>
    /// 写待裁决计数。<c>internal</c> 是为了让排版测试不依赖 Core 服务就能推动
    /// 这段滚动；生产路径只有服务端重读调用它。
    /// </summary>
    internal void ShowPendingCount(int count)
    {
        var from = _countValue;
        _countValue = count;
        var roll = RollCountOnNextLoad && MotionSettings.Enabled;
        RollCountOnNextLoad = false;
        var generation = ++_countRollGeneration;
        if (!roll || from == count)
        {
            CountText = $"{count} 条";
            return;
        }
        _ = RollCountAsync(from, count, generation);
    }

    private async Task RollCountAsync(int from, int count, int generation)
    {
        await AnimateAsync(DecisionCountRollDuration, eased =>
        {
            if (generation != _countRollGeneration) return;
            // 计数只许单调收敛：过冲曲线用在数字上会读出「-1 条」。
            var clamped = Math.Clamp(eased, 0, 1);
            var value = from + (count - from) * clamped;
            CountText = $"{Math.Round(value, MidpointRounding.AwayFromZero)} 条";
        });
        if (generation == _countRollGeneration) CountText = $"{count} 条";
    }

    /// <summary>
    /// 让被裁决的行左移 8px 并淡出。reduced-motion 下直接置位、不做位移：行本来
    /// 就会在服务端重读后消失，没有需要演的东西。
    /// </summary>
    internal async Task PlayDecisionExitAsync(ProposalRow row)
    {
        if (!MotionSettings.Enabled)
        {
            row.ExitOffset = 0;
            row.ExitOpacity = 1;
            return;
        }
        // 签名曲线带过冲，过程中会短暂越过 8px；落点仍精确写在 8px 上，曲线只
        // 负责过程。
        await AnimateAsync(DecisionExitDuration, eased =>
        {
            row.ExitOpacity = Math.Clamp(1 - eased, 0, 1);
            row.ExitOffset = -DecisionExitDistance * eased;
        });
        row.ExitOffset = -DecisionExitDistance;
        row.ExitOpacity = 0;
    }

    private static async Task AnimateAsync(TimeSpan duration, Action<double> apply)
    {
        var start = Stopwatch.StartNew();
        while (true)
        {
            var t = Math.Clamp(
                start.Elapsed.TotalMilliseconds / duration.TotalMilliseconds, 0, 1);
            if (t >= 1) return;
            apply(MotionPlan.SignatureEasing.Ease(t));
            await Task.Delay(Frame);
        }
    }
}
