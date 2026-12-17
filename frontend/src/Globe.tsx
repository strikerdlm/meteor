import { useEffect, useRef, useState } from "react";
import { Crosshair, Minus, Plus } from "lucide-react";
import {
  Euler,
  Group,
  Mesh,
  OrthographicCamera,
  PlaneGeometry,
  Quaternion,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  TextureLoader,
  Vector3,
  WebGLRenderer,
} from "three";
import type { Pass, Qth } from "./api";
import { date } from "./api";

const rad = Math.PI / 180;
const clamp = (x: number, a: number, b: number) => Math.min(Math.max(x, a), b);
function vector(lat: number, lon: number, height = 0) {
  const y = lat * rad,
    x = lon * rad;
  return new Vector3(
    Math.sin(x) * Math.cos(y),
    Math.sin(y),
    Math.cos(x) * Math.cos(y),
  ).multiplyScalar(1 + height / 6371);
}

// Textures are display-encoded composites. Illumination is studio lighting for
// contrast, deliberately independent of contact time or live weather.
const surface = `
uniform sampler2D dayMap,nightMap,cloudMap;
varying vec2 vUv;
varying vec3 normalView;
void main(){
 vec3 n=normalize(normalView);
 vec3 day=texture2D(dayMap,vUv).rgb;
 vec3 dark=texture2D(nightMap,vUv).rgb;
 float clouds=texture2D(cloudMap,vUv).r;
 float sun=dot(n,normalize(vec3(-0.91,0.35,-0.12)));
 float light=smoothstep(-0.23,0.42,sun);
 float ocean=smoothstep(0.01,0.12,day.b-day.r);
 day=mix(day*vec3(1.04,1.02,0.93),vec3(0.018,0.095,0.19)+day*vec3(0.35,0.54,0.7),ocean);
 day*=vec3(1.1,1.17,1.04);
 day=mix(day,vec3(0.8,0.88,1.),pow(clouds,2.1)*mix(.47,.93,ocean));
 day*=0.62+0.45*max(0.,sun);
 float city=pow(smoothstep(.095,.82,dark.r),1.3);
 vec3 night=dark*vec3(.18,.18,.21)+vec3(.002,.005,.012)+clouds*vec3(.026,.036,.06);
 night+=city*vec3(1.68,.99,.39);
 float limb=1.-max(n.z,0.);
 vec3 color=mix(night,day,light);
 color+=vec3(0.09,0.29,0.60)*pow(limb,3.5)*(.08+light);
 color+=vec3(0.54,0.76,1.)*pow(limb,11.)*light;
 gl_FragColor=vec4(color,1.);
}`;

function stars(element: HTMLCanvasElement) {
  const ctx = element.getContext("2d")!;
  const w = (element.width = element.clientWidth * 2),
    h = (element.height = element.clientHeight * 2);
  let seed = 291;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < (w * h) / 2900; i++) {
    const x = random() * w,
      y = random() * h,
      size = random() ** 4 * 1.78 + 0.8;
    ctx.fillStyle =
      "rgba(180,212,255," +
      (0.18 + random() * 0.75) * Math.min(1, (x / w) * 2 + 0.12) +
      ")";
    ctx.beginPath();
    ctx.arc(x, y, size * 0.78, 0, Math.PI * 2);
    ctx.fill();
  }
}

function makeScene(canvas: HTMLCanvasElement, redraw: () => void) {
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: "low-power",
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const scene = new Scene(),
    camera = new OrthographicCamera(-1, 1, 1, -1, 0.01, 12);
  camera.position.z = 5;
  const loader = new TextureLoader();
  const textures = ["earth", "night", "clouds"].map((name) =>
    loader.load("/" + name + ".webp", redraw),
  );
  const earth = new Mesh(
    new SphereGeometry(1, 192, 112),
    new ShaderMaterial({
      uniforms: {
        dayMap: { value: textures[0] },
        nightMap: { value: textures[1] },
        cloudMap: { value: textures[2] },
      },
      vertexShader: `varying vec2 vUv;varying vec3 normalView;
   void main(){vUv=uv;normalView=normalMatrix*normal;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader: surface,
    }),
  );
  earth.rotation.y = -Math.PI / 2;
  const globe = new Group();
  globe.add(earth);
  const atmosphere = new Mesh(
    new PlaneGeometry(2.4, 2.4),
    new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      vertexShader: `varying vec2 xy;void main(){xy=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader: `varying vec2 xy;void main(){
     float h=max(length(xy)-1.,0.);
     float sun=smoothstep(-0.3,1.,dot(xy,vec2(-.74,.66)));
     float glow=(.075+.925*sun)*(.83*exp(-h*125.)+.53*exp(-h*27.));
     gl_FragColor=vec4(.09+.58*exp(-h*200.),.5+.34*exp(-h*130.),1.,glow);
   }`,
    }),
  );
  atmosphere.position.z = -1.1;
  scene.add(atmosphere, globe);
  return {
    resize(
      width: number,
      height: number,
      x: number,
      y: number,
      radius: number,
    ) {
      if (
        canvas.width !== Math.floor(width * renderer.getPixelRatio()) ||
        canvas.height !== Math.floor(height * renderer.getPixelRatio())
      )
        renderer.setSize(width, height, false);
      camera.left = -x / radius;
      camera.right = (width - x) / radius;
      camera.top = y / radius;
      camera.bottom = (y - height) / radius;
      camera.updateProjectionMatrix();
    },
    draw(rotation: Quaternion) {
      globe.quaternion.copy(rotation);
      renderer.render(scene, camera);
    },
    dispose() {
      for (const mesh of [earth, atmosphere]) {
        mesh.geometry.dispose();
        mesh.material.dispose();
      }
      textures.forEach((t) => t.dispose());
      renderer.dispose();
    },
  };
}

type Props = { qth: Qth; pass?: Pass; sample?: number };
export default function Globe({ qth, pass, sample }: Props) {
  const host = useRef<HTMLDivElement>(null),
    canvas = useRef<HTMLCanvasElement>(null),
    sky = useRef<HTMLCanvasElement>(null);
  const marker = useRef<HTMLDivElement>(null),
    sat = useRef<HTMLDivElement>(null);
  const past = useRef<SVGPathElement>(null),
    future = useRef<SVGPathElement>(null);
  const action = useRef<(step: number) => void>(() => {});
  const [fallback, setFallback] = useState(false);
  const state = useRef({ qth, pass, sample });
  const repaint = useRef(() => {});
  useEffect(() => {
    state.current = { qth, pass, sample };
    repaint.current();
  }, [qth, pass, sample]);
  useEffect(() => {
    const box = host.current!,
      view = canvas.current!,
      background = sky.current!;
    let frame = 0,
      dead = false,
      yaw = 0,
      pitch = 0,
      zoom = 1;
    let drag: { x: number; y: number } | null = null;
    let scene: ReturnType<typeof makeScene>;
    function redraw() {
      if (!frame && !dead) frame = requestAnimationFrame(draw);
    }
    if (!view.getContext("webgl2", { alpha: true, antialias: true })) {
      setFallback(true);
      return;
    }
    try {
      scene = makeScene(view, redraw);
    } catch {
      setFallback(true);
      return;
    }
    function draw() {
      frame = 0;
      const { qth, pass, sample } = state.current;
      const w = box.clientWidth,
        h = box.clientHeight;
      if (!w || !h) return;
      const small = w < 760,
        r = Math.min(w * (small ? 0.49 : 0.336), h * 0.91) * zoom;
      const cx = w * (small ? 0.5 : 0.665),
        cy = h * (small ? 0.91 : 0.89);
      const rot = new Quaternion().setFromEuler(
        new Euler(
          clamp(qth.lat - 12 + pitch, -88, 88) * rad,
          -(qth.lon + 29 + yaw) * rad,
          -41 * rad,
          "ZXY",
        ),
      );
      scene.resize(w, h, cx, cy, r);
      scene.draw(rot);
      const project = (point: Vector3) => {
        point.applyQuaternion(rot);
        return {
          x: cx + point.x * r,
          y: cy - point.y * r,
          visible: point.z > 0 || point.x ** 2 + point.y ** 2 > 1,
        };
      };
      function place(el: HTMLElement, p: ReturnType<typeof project>) {
        el.hidden = !p.visible || p.y < 0 || p.y > h || p.x < 0 || p.x > w;
        el.style.left = p.x + "px";
        el.style.top = p.y + "px";
        el.classList.toggle("edge", p.x > w - (small ? 164 : 225));
        el.classList.toggle("low", p.y < (small ? 45 : 85));
      }
      place(marker.current!, project(vector(qth.lat, qth.lon)));
      if (!pass || !sat.current || !past.current || !future.current) return;
      const points = pass.track.map((p) => project(vector(...p)));
      // Pick a visible northern point on this pass until the operator scrubs it.
      const idx =
        sample ?? (pass.samples[0].lat < pass.samples.at(-1)!.lat ? 23 : 1);
      const at = pass.samples[idx];
      const current = project(vector(at.lat, at.lon, at.height));
      place(sat.current, current);
      sat.current.title = "Pass preview · " + date(at.time) + " UTC";
      const cut =
        Math.round((Date.parse(at.time) - Date.parse(pass.tca)) / 20000) +
        Math.floor(points.length / 2);
      function path(slice: typeof points) {
        let drawing = false,
          d = "";
        for (const p of slice) {
          if (p.visible)
            d +=
              (drawing ? "L" : "M") +
              p.x.toFixed(2) +
              " " +
              p.y.toFixed(2) +
              " ";
          drawing = p.visible;
        }
        return d;
      }
      past.current.setAttribute("d", path([...points.slice(0, cut), current]));
      future.current.setAttribute(
        "d",
        path([current, ...points.slice(cut + 1)]),
      );
    }
    const resize = new ResizeObserver(() => {
      stars(background);
      redraw();
    });
    resize.observe(box);
    action.current = (step) => {
      if (step === 0) {
        zoom = 1;
        yaw = 0;
        pitch = 0;
      } else zoom = clamp(zoom * 1.18 ** step, 0.55, 1.75);
      redraw();
    };
    repaint.current = redraw;
    view.onpointerdown = (e) => {
      view.setPointerCapture(e.pointerId);
      drag = { x: e.clientX, y: e.clientY };
    };
    view.onpointermove = (e) => {
      if (!drag) return;
      yaw -= ((e.clientX - drag.x) * 0.15) / zoom;
      pitch += ((e.clientY - drag.y) * 0.15) / zoom;
      drag = { x: e.clientX, y: e.clientY };
      redraw();
    };
    view.onlostpointercapture = () => {
      drag = null;
    };
    view.onkeydown = (e) => {
      if (!["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown"].includes(e.key))
        return;
      e.preventDefault();
      yaw += e.key === "ArrowRight" ? 5 : e.key === "ArrowLeft" ? -5 : 0;
      pitch += e.key === "ArrowUp" ? 5 : e.key === "ArrowDown" ? -5 : 0;
      redraw();
    };
    return () => {
      dead = true;
      cancelAnimationFrame(frame);
      resize.disconnect();
      scene.dispose();
    };
  }, []);
  return (
    <div className="globe" ref={host}>
      <canvas ref={sky} className="stars" aria-hidden="true" />
      <canvas
        ref={canvas}
        tabIndex={fallback ? -1 : 0}
        aria-label="Pass preview globe. Drag or use arrow keys to rotate."
        className="earth"
      />
      {fallback ? (
        <div className="flat">3D preview requires WebGL 2</div>
      ) : (
        <>
          <svg className="track" aria-hidden="true">
            {pass && (
              <>
                <path ref={past} />
                <path ref={future} strokeDasharray="10 9" />
              </>
            )}
          </svg>
          <div className="pin" ref={marker}>
            <span>{qth.name}</span>
          </div>
          {pass && (
            <div ref={sat} className="craft">
              <img src="/spacecraft.webp" alt="" />
              <span>{pass.satellite}</span>
            </div>
          )}
          <div className="zoom">
            <button
              title="Zoom in"
              aria-label="Zoom in"
              onClick={() => action.current(1)}
            >
              <Plus />
            </button>
            <button
              title="Zoom out"
              aria-label="Zoom out"
              onClick={() => action.current(-1)}
            >
              <Minus />
            </button>
            <button
              title="Recenter"
              aria-label="Recenter"
              onClick={() => action.current(0)}
            >
              <Crosshair />
            </button>
          </div>
        </>
      )}
    </div>
  );
}
