import SwiftUI

/// Original calm, layered organic sphere in the app's teal palette.
/// - Breathes gently when idle
/// - Ripples smoothly with voiceLevel (0...1)
/// - Slows and dims when paused
/// - Displays learning progress as a thin outer ring
/// - Respects Reduce Motion and pauses frame updates when the window is hidden
struct ResonanceSphereView: View {
    let isPaused: Bool
    let voiceLevel: Double
    let learningProgress: Double // 0.0...1.0
    let showLearningRing: Bool
    let isWindowHidden: Bool

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let interval: TimeInterval = isPaused ? 0.5 : (1.0 / 30.0)
        TimelineView(.animation(minimumInterval: interval, paused: reduceMotion || isWindowHidden)) { timeline in
            let t = reduceMotion ? 0.0 : timeline.date.timeIntervalSinceReferenceDate
            SphereCanvas(
                time: t,
                isPaused: isPaused,
                voiceLevel: isPaused ? 0.0 : min(max(voiceLevel, 0.0), 1.0),
                learningProgress: min(max(learningProgress, 0.0), 1.0),
                showLearningRing: showLearningRing,
                reduceMotion: reduceMotion
            )
        }
        .frame(width: 280, height: 280)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(isPaused ? "Voice monitor sphere, paused" : "Voice monitor sphere, listening")
    }
}

private struct SphereCanvas: View {
    let time: Double
    let isPaused: Bool
    let voiceLevel: Double
    let learningProgress: Double
    let showLearningRing: Bool
    let reduceMotion: Bool

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2.0, y: size.height / 2.0)
            let baseRadius = min(size.width, size.height) * 0.36

            // Slow down time factor when paused
            let speed = isPaused ? 0.25 : 1.0
            let t = time * speed

            // Gentle idle breathing (~5.5s cycle), reduced when paused or Reduce Motion
            let breathAmp = (reduceMotion || isPaused) ? 0.0 : 0.035
            let breath = 1.0 + breathAmp * sin(t * 1.15)
            let dimFactor: Double = isPaused ? 0.52 : 1.0

            // Thin learning progress ring around the sphere
            if showLearningRing {
                let ringRadius = min(size.width, size.height) * 0.45
                var trackPath = Path()
                trackPath.addArc(
                    center: center,
                    radius: ringRadius,
                    startAngle: .degrees(-90),
                    endAngle: .degrees(270),
                    clockwise: false
                )
                context.stroke(
                    trackPath,
                    with: .color(AppColors.mint.opacity(0.45 * dimFactor)),
                    style: StrokeStyle(lineWidth: 3.0, lineCap: .round)
                )

                if learningProgress > 0 {
                    var progressPath = Path()
                    progressPath.addArc(
                        center: center,
                        radius: ringRadius,
                        startAngle: .degrees(-90),
                        endAngle: .degrees(-90 + 360.0 * learningProgress),
                        clockwise: false
                    )
                    context.stroke(
                        progressPath,
                        with: .color(AppColors.tealAccent.opacity(0.9 * dimFactor)),
                        style: StrokeStyle(lineWidth: 3.5, lineCap: .round)
                    )
                }
            }

            // Soft outer halo
            let haloRadius = baseRadius * (1.28 * breath + voiceLevel * 0.12)
            let haloRect = CGRect(
                x: center.x - haloRadius,
                y: center.y - haloRadius,
                width: haloRadius * 2,
                height: haloRadius * 2
            )
            context.fill(
                Path(ellipseIn: haloRect),
                with: .radialGradient(
                    Gradient(colors: [
                        AppColors.mint.opacity(0.42 * dimFactor),
                        AppColors.mint.opacity(0.0)
                    ]),
                    center: center,
                    startRadius: baseRadius * 0.4,
                    endRadius: haloRadius
                )
            )

            // Three soft organic flowing layers in the palette
            let layers: [(scale: Double, freq1: Double, freq2: Double, phaseOffset: Double, colors: [Color])] = [
                (
                    1.04 * breath,
                    3.0, 5.0, 0.0,
                    [AppColors.mint.opacity(0.85 * dimFactor), AppColors.tealAccent.opacity(0.55 * dimFactor)]
                ),
                (
                    0.92 * breath,
                    4.0, 6.0, 1.7,
                    [AppColors.tealAccent.opacity(0.78 * dimFactor), AppColors.darkTeal.opacity(0.68 * dimFactor)]
                ),
                (
                    0.76 * breath,
                    2.0, 5.0, 3.1,
                    [AppColors.darkTeal.opacity(0.82 * dimFactor), AppColors.deepSlate.opacity(0.74 * dimFactor)]
                )
            ]

            for layer in layers {
                let rippleAmp = reduceMotion ? 0.0 : (isPaused ? 0.008 : (0.018 + voiceLevel * 0.085))
                let path = organicBlobPath(
                    center: center,
                    radius: baseRadius * layer.scale,
                    time: t + layer.phaseOffset,
                    freq1: layer.freq1,
                    freq2: layer.freq2,
                    amplitude: rippleAmp
                )
                context.fill(
                    path,
                    with: .radialGradient(
                        Gradient(colors: layer.colors),
                        center: CGPoint(
                            x: center.x - baseRadius * 0.16,
                            y: center.y - baseRadius * 0.18
                        ),
                        startRadius: baseRadius * 0.05,
                        endRadius: baseRadius * layer.scale * 1.15
                    )
                )
            }
        }
    }

    private func organicBlobPath(
        center: CGPoint,
        radius: Double,
        time: Double,
        freq1: Double,
        freq2: Double,
        amplitude: Double
    ) -> Path {
        let steps = 72
        var points: [CGPoint] = []
        points.reserveCapacity(steps)

        for i in 0..<steps {
            let angle = (Double(i) / Double(steps)) * .pi * 2.0
            let wave1 = sin(angle * freq1 + time * 1.4)
            let wave2 = cos(angle * freq2 - time * 1.05)
            let offset = 1.0 + amplitude * (0.6 * wave1 + 0.4 * wave2)
            let r = radius * offset
            points.append(
                CGPoint(
                    x: center.x + cos(angle) * r,
                    y: center.y + sin(angle) * r
                )
            )
        }

        var path = Path()
        guard let first = points.first, let last = points.last else { return path }
        let startMid = CGPoint(x: (last.x + first.x) / 2.0, y: (last.y + first.y) / 2.0)
        path.move(to: startMid)

        for i in 0..<points.count {
            let current = points[i]
            let next = points[(i + 1) % points.count]
            let mid = CGPoint(x: (current.x + next.x) / 2.0, y: (current.y + next.y) / 2.0)
            path.addQuadCurve(to: mid, control: current)
        }
        path.closeSubpath()
        return path
    }
}
