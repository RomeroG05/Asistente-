import { useEffect, useRef } from "react";
import type { JarvisState, Levels } from "./useJarvis";

const CYAN = [89, 214, 255];
const PALE = [168, 236, 255];
const AMBER = [255, 158, 61];
const DIM = [70, 110, 130];

const rgba = (c: number[], a: number) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

interface Props {
  state: JarvisState;
  levels: React.MutableRefObject<Levels>;
}

/**
 * Núcleo holográfico. Todo lo que se mueve viene de datos reales:
 * - el anillo polar es el historial de los últimos ~5 s de nivel de audio
 *   (micrófono al escuchar o dormir, voz de Jarvis al hablar);
 * - el núcleo crece y brilla con el nivel instantáneo;
 * - los anillos de marcas sólo giran mientras Jarvis piensa.
 */
export function Orb({ state, levels }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const el = canvas.current!;
    const ctx = el.getContext("2d")!;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    const HIST = 120;
    const history = new Float32Array(HIST);
    let head = 0;
    let smooth = 0;
    let spin = 0;
    let wake = 0; // 0 dormido .. 1 activo, interpolado
    let lastSample = 0;
    let last = performance.now();
    let raf = 0;

    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      const { width, height } = el.getBoundingClientRect();
      el.width = Math.round(width * dpr);
      el.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    const frame = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const s = stateRef.current;
      const { width: w, height: h } = el.getBoundingClientRect();
      const cx = w / 2;
      const cy = h / 2;
      const R = Math.min(w, h) / 2 - 6;

      const active = s !== "sleeping" && s !== "offline" && s !== "starting";
      wake += ((active ? 1 : 0) - wake) * Math.min(1, dt * 4);
      const src = s === "speaking" ? levels.current.out : levels.current.in;
      const gain = s === "speaking" || s === "listening" ? 1 : 0.6;
      smooth += (src * gain - smooth) * Math.min(1, dt * 14);
      if (now - lastSample > 40) {
        history[head] = smooth;
        head = (head + 1) % HIST;
        lastSample = now;
      }
      if (s === "thinking" && !reduce.matches) spin += dt * 0.9;

      const color =
        s === "offline" ? DIM : s === "thinking" ? AMBER : s === "speaking" ? PALE : CYAN;
      const alpha = 0.35 + 0.65 * wake;

      ctx.clearRect(0, 0, w, h);
      ctx.save();
      ctx.translate(cx, cy);

      // Anillo exterior de marcas (120; una larga cada 10).
      ctx.save();
      ctx.rotate(spin * 0.35);
      for (let i = 0; i < 120; i++) {
        const long = i % 10 === 0;
        const a = (i / 120) * Math.PI * 2;
        const r0 = R * (long ? 0.9 : 0.94);
        ctx.strokeStyle = rgba(color, (long ? 0.9 : 0.45) * alpha);
        ctx.lineWidth = long ? 2 : 1;
        ctx.beginPath();
        ctx.moveTo(Math.cos(a) * r0, Math.sin(a) * r0);
        ctx.lineTo(Math.cos(a) * R, Math.sin(a) * R);
        ctx.stroke();
      }
      ctx.restore();

      // Anillo sólido con resplandor según el nivel.
      ctx.shadowColor = rgba(color, 0.8);
      ctx.shadowBlur = reduce.matches ? 18 * wake + 8 : 12 + smooth * 40 * wake;
      ctx.strokeStyle = rgba(color, 0.85 * alpha);
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, R * 0.8, 0, Math.PI * 2);
      ctx.stroke();
      ctx.shadowBlur = 0;

      // Anillo discontinuo interior, gira al revés mientras piensa.
      ctx.save();
      ctx.rotate(-spin);
      ctx.setLineDash([R * 0.05, R * 0.035]);
      ctx.strokeStyle = rgba(color, 0.5 * alpha);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(0, 0, R * 0.66, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // Anillo polar: historial real del nivel de audio.
      const base = R * 0.47;
      const span = R * 0.17;
      ctx.strokeStyle = rgba(color, 0.28 * alpha);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(0, 0, base, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeStyle = rgba(color, 0.9 * alpha);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      // Con movimiento reducido el historial no se desplaza: sólo queda la base.
      for (let i = 0; i < (reduce.matches ? 0 : HIST); i++) {
        const v = history[(head + i) % HIST];
        const a = (i / HIST) * Math.PI * 2 - Math.PI / 2;
        const r1 = base + Math.min(1, v) * span;
        ctx.moveTo(Math.cos(a) * base, Math.sin(a) * base);
        ctx.lineTo(Math.cos(a) * r1, Math.sin(a) * r1);
      }
      ctx.stroke();

      // Núcleo.
      const core = R * (reduce.matches ? 0.2 + 0.04 * wake : 0.2 + 0.1 * smooth * wake);
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, core * 1.9);
      g.addColorStop(0, rgba([235, 251, 255], 0.95 * alpha));
      g.addColorStop(0.35, rgba(color, 0.75 * alpha));
      g.addColorStop(1, rgba(color, 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(0, 0, core * 1.9, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [levels]);

  return <canvas ref={canvas} className="orb" aria-hidden="true" />;
}
