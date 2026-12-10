"""Fort Ord material recipes: one MaterialCraft node graph per material.

Each recipe adds nodes to a `Graph` and ends in `finish`. Colours are written as sRGB hex and
converted to the graph's linear space by `hexrgb`; the basecolor export encodes them back to sRGB.
Sizes follow common WWII 700/800-series temporary construction and 1960s US Army practice; each
entry's `notes` records the basis. Only MaterialCraft atomic nodes and generators from its bundled
node library (assets/sbs, MIT OR Apache-2.0) are used: no photos, scans or bitmaps.

Exported maps (see build.py): basecolor (sRGB), normal (OpenGL, +Y up), orm (R AO, G roughness,
B metalness, linear), height (16-bit). Extra roughness/metallic/AO/opacity outputs exist only so
the CLI's lit preview reads the right channels; they are not exported.
"""

L = "sbs://"
PERLIN = L + "noise_perlin_noise_v2.sbs#perlin_noise"
CLOUDS2 = L + "noise_clouds_2_v2.sbs#clouds_2"
CLOUDS3 = L + "noise_clouds_3_v2.sbs#clouds_3"
FSUM3 = L + "noise_fractal_sum_3_v2.sbs#fractal_sum_3"
GAUSS = L + "noise_gaussian_noise_v2.sbs#gaussian_noise"
CELLS4 = L + "noise_cells_4_v2.sbs#cells_4"
CRYSTAL = L + "noise_crystal_1.sbs#crystal_1"
DIRNOISE = L + "noise_directional_noise_1_v2.sbs#directional_noise_1"
ANISO = L + "noise_anisotropic_noise_v2.sbs#anisotropic_noise_v2"
MOIST = L + "noise_moisture_noise_1_v2.sbs#moisture_noise_1"
CREASED = L + "noise_creased.sbs#creased"
PLASMA = L + "noise_plasma.sbs#plasma"
LIQUID = L + "noise_liquid.sbs#liquid"
G_CONCRETE = L + "grunge_concrete.sbs#grunge_concrete"
G_LEAKS = L + "grunge_leaks.sbs#grunge_leaks"
G_GALV = L + "grunge_galvanic_large.sbs#grunge_galvanic_large"
G_GALV_S = L + "grunge_galvanic_small.sbs#grunge_galvanic_small"
G_RUST = L + "grunge_rust_fine.sbs#grunge_rust_fine"
G_STREAKS = L + "noise_grunge_map_005.sbs#grunge_map_005"
G_SPOTS = L + "grunge_spots.sbs#grunge_spots"
TILEGEN = L + "pattern_tile_generator.sbs#tile_generator"
GRAD = L + "gradient_linear_1.sbs#gradient_linear_1"
STRIPES = L + "pattern_stripes.sbs#stripes"
WEAVE = L + "pattern_weave_generator.sbs#weave_generator"

# tile generator pattern codes (measured): 2 square, 3 disc, 4-7 bells, 8 pyramid, 9 bevelled square, 11 wave
SQUARE, DISC, BELL, PYRAMID, BEVEL, WAVE = 2, 3, 5, 8, 9, 11

# normal node: slope = 0.003 * intensity * (height change per tile width)  (measured; resolution independent)
NORMAL_K = 0.003

MATERIALS = []


def material(name, era, meters, depth_m, category, notes):
    def wrap(fn):
        MATERIALS.append({"name": name, "era": era, "meters_per_tile": meters, "height_depth_m": depth_m,
                          "category": category, "notes": notes, "recipe": fn})
        return fn
    return wrap


# ---------------------------------------------------------------------------------------------
# building blocks


def n(g, entry, seed=None, **p):
    # perlin, gaussian and crystal noise stop tiling (or go flat) above scale 32 in this library:
    # make finer noise by tiling a coarser one k x k with an integer transform, which stays seamless
    k = 1
    if entry in (PERLIN, GAUSS, CRYSTAL) and p.get("scale", 0) > 32:
        k = -(-int(p["scale"]) // 32)
        p = dict(p, scale=int(round(p["scale"] / k)))
    nid = g.lib(entry, **p)
    if seed is not None:
        g.base(nid, "randomseed", seed)
    return g.xform(nid, float(k), float(k)) if k > 1 else nid


def fbm(g, seed=0):
    """tileable fractal noise (stands in for Fractal sum 3, which does not tile at its defaults)"""
    a = n(g, CLOUDS2, seed=seed, scale=2)
    b = n(g, PERLIN, seed=seed + 1, scale=8)
    c = n(g, PERLIN, seed=seed + 2, scale=24)
    return g.blend(sc(g, c, 0.4, 0.6), g.blend(sc(g, b, 0.3, 0.7), a, "overlay", opacity=0.6), "overlay", opacity=0.5)


def cells(g, scale_, seed=None):
    """Cells 4 noise; its execution budget stops near scale 90, so finer cells tile a coarser noise k x k"""
    k = 1 if scale_ <= 90 else (2 if scale_ <= 180 else 3)
    c = n(g, CELLS4, seed=seed, scale=int(round(scale_ / k)))
    return g.xform(c, sx=float(k), sy=float(k)) if k > 1 else c


def remap(g, src, lo, hi, mid=0.5):
    """stretch src so [lo, hi] becomes [0, 1]"""
    return g.levels(src, in_low=lo, in_high=hi, mid=mid)


def thresh(g, src, at, soft=0.05):
    """0 below `at`, 1 above, with a soft edge"""
    return g.levels(src, in_low=max(0.0, at - soft), in_high=min(1.0, at + soft))


def sc(g, src, lo, hi):
    """map 0..1 into lo..hi"""
    return g.levels(src, out_low=lo, out_high=hi)


def inv(g, src):
    return g.levels(src, out_low=1.0, out_high=0.0)


def mul(g, a, b):
    return g.blend(a, b, "mul")


def add(g, a, b, opacity=1.0):
    return g.blend(a, b, "add", opacity=opacity)


def sub(g, amount, from_):
    """from_ - amount"""
    return g.blend(amount, from_, "sub")


def over(g, fg, bg, m, opacity=1.0):
    """fg over bg where mask m is white"""
    return g.blend(fg, bg, "copy", opacity=opacity, mask=m)


def tint(g, base, hexcol, m, opacity=1.0):
    return over(g, g.color(hexcol), base, m, opacity)


def rot90(g, src):
    t = g.node("transformation", matrix=[0.0, -1.0, 1.0, 0.0], offset=[0.0, 0.0])
    return g.link(src, t, "input")


def cavity_ao(g, height, radius=6.0, strength=0.12, floor=0.35):
    """ambient occlusion from height: darker where the blurred surroundings stand higher"""
    diff = sub(g, height, g.blur(height, radius))  # blur - height
    return g.levels(diff, in_high=strength, out_low=1.0, out_high=floor)


def finish(g, base, height, rough, metal, depth_m, meters, ao=None, ao_radius=6.0, ao_strength=0.12, ao_floor=0.4,
           normal_boost=1.5, alpha=None):
    """outputs: basecolor (+alpha), normal, orm, height; returns the normal intensity used"""
    if ao is None:
        ao = cavity_ao(g, height, ao_radius, ao_strength, ao_floor)
    # node ids are ints; constants are always written as floats
    if isinstance(metal, float):
        metal = g.gray(metal)
    if isinstance(rough, float):
        rough = g.gray(rough)
    intensity = round(min(10.0, normal_boost * depth_m / (meters * NORMAL_K)), 3)
    if alpha is not None:
        s = g.node("channels_shuffle", red=0, green=1, blue=2, alpha=4)
        g.link(base, s, "input1")
        g.link(alpha, s, "input2")
        g.output(alpha, "opacity", usage=7)
        base = s
    g.output(base, "basecolor")
    g.output(g.normal(height, intensity), "normal")
    g.output(g.orm(ao, rough, metal), "orm", usage=9)
    g.output(height, "height", bits=16)
    g.output(rough, "roughness")
    g.output(metal, "metallic")
    g.output(ao, "ambientocclusion")
    return intensity


def shade(hexcol, amount):
    h = hexcol.lstrip("#")
    c = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    c = [v + (255 - v) * amount if amount >= 0 else v * (1 + amount) for v in c]
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


def ramp(g, count, horizontal=False):
    """1 at the top (left) of each of `count` bands, 0 at the bottom (right)"""
    return n(g, GRAD, Tiling=count, rotation=1 if horizontal else 0)


def curve(g, src, pts):
    c = g.node("curve")
    g.param(c, "curve", [[float(x), float(y)] for x, y in pts])
    return g.link(src, c, "input")


def rows(g, count, seed, gap=0.0015):
    """one long board per row with one butt joint at a random place.
    Returns (mask: 1 on wood, 0 in the joints; tone: a random grey per board)"""
    p = dict(x_amount=1, y_amount=count, pattern=SQUARE, position_offset=0.37, position_offset_random=1.0,
             offset_random_seed=seed, interstice=[gap, 0.0, 0.0, 0.0])
    m = n(g, TILEGEN, luminance_random=0.0, **p)
    tone = n(g, TILEGEN, luminance_random=1.0, **p)
    return m, tone


def bond(g, x, y, gap_x, gap_y, seed=0, offset=0.5):
    """running bond (bricks, blocks, shingles), half offset every other row.
    Returns (mask: 1 on a unit, 0 in the joints; tone: a random grey per unit; bevel: bevelled units)"""
    p = dict(x_amount=x, y_amount=y, position_offset=offset, interstice=[gap_x, gap_y, 0.0, 0.0])
    m = n(g, TILEGEN, pattern=SQUARE, luminance_random=0.0, **p)
    tone = n(g, TILEGEN, seed=seed, pattern=SQUARE, luminance_random=1.0, **p)
    bev = n(g, TILEGEN, pattern=BEVEL, luminance_random=0.0, **p)
    return m, tone, bev


def wood_grain(g, rows_n, tone, seed=0, strength=6.0):
    """fine long streaks along x, shifted per board so each board has its own grain"""
    a = n(g, ANISO, seed=seed, X_Amount=3, Y_Amount=rows_n * 14, smoothness=0.6, disorder=0.15)
    return g.dwarp(a, tone, strength, angle=0.25)


def strands(g, seed=0, warp=10.0, count=160, smooth=0.25):
    """tangled strands in every direction: horizontal and rotated anisotropic noise, warped (tileable, cheap)"""
    a = n(g, ANISO, seed=seed, X_Amount=6, Y_Amount=count, smoothness=smooth, disorder=0.3)
    b = rot90(g, n(g, ANISO, seed=seed + 1, X_Amount=6, Y_Amount=count, smoothness=smooth, disorder=0.3))
    return g.warp(g.blend(a, b, "max"), n(g, PERLIN, seed=seed + 2, scale=6), warp)


def cracks(g, scale_=6, width=0.06, seed=0, amount=0.5, warp=3.0, radius=4.0):
    """thin crack network (1 = crack): the narrow valleys between crystal cells, roughened, kept to part of the tile"""
    c = n(g, CRYSTAL, seed=seed, scale=scale_)
    lines = thresh(g, sub(g, c, g.blur(c, radius)), width, width * 0.5)
    lines = g.warp(lines, n(g, PERLIN, seed=seed + 1, scale=16), warp)
    keep = thresh(g, n(g, CLOUDS2, seed=seed + 2, scale=2), 1.0 - amount, 0.12)
    return mul(g, lines, keep)


def weave(g, threads, gap=0.12, shape=0.55):
    """plain weave, `threads` threads per tile each way (rounded to even), 0 in the gaps, 1 on a thread crown.
    Warp runs along y, weft along x; each passes over then under alternate crossings (smooth checker of bumps)."""
    rep = max(1, int(round(threads / 40.0)))  # build ~40 threads and repeat the tile (cheap, still seamless)
    N = max(2, int(round(threads / rep / 2.0)) * 2)
    lo = min(0.45, gap / 2.0)
    s = 0.15 + 0.3 * shape  # fuller (flatter-topped) threads for larger shape
    prof = [(0.0, 0.0), (lo, 0.0), (min(0.49, lo + s), 0.8), (0.5, 1.0), (max(0.51, 1.0 - lo - s), 0.8), (1.0 - lo, 0.0), (1.0, 0.0)]
    bx = curve(g, ramp(g, N, horizontal=True), prof)  # across the warp threads
    by = curve(g, ramp(g, N), prof)  # across the weft threads
    # smooth checker of the crossings: 1 - |a - b| for triangle waves a(x), b(y) of period two threads
    tri = [(0.0, 0.5), (0.25, 0.0), (0.75, 1.0), (1.0, 0.5)]
    ta = curve(g, ramp(g, N // 2, horizontal=True), tri)
    tb = curve(g, ramp(g, N // 2), tri)
    d = g.blend(ta, tb, "difference")
    cw = curve(g, d, [(0.0, 1.0), (0.25, 0.9), (0.75, 0.1), (1.0, 0.0)])  # 1 where the warp passes over
    cf = inv(g, cw)
    warp = mul(g, bx, sc(g, cw, 0.35, 1.0))
    weft = mul(g, by, sc(g, cf, 0.35, 1.0))
    w = g.blend(warp, weft, "max")
    return g.xform(w, float(rep), float(rep)) if rep > 1 else w


# ---------------------------------------------------------------------------------------------
# wood siding

SIDING_N = 15  # 1x6 drop siding, 5-1/4 in (133 mm) exposure: 15 courses in 2.0 m


def siding(g, paint, dirt, state):
    r = ramp(g, SIDING_N)
    # drop-siding (novelty) profile: ramp 1 = top of course (cove under the course above), 0 = bottom edge
    prof = curve(g, r, [(0.0, 0.88), (0.04, 0.99), (0.45, 1.0), (0.78, 0.97), (0.86, 0.78), (0.93, 0.45), (1.0, 0.25)])
    bm, bd = rows(g, SIDING_N, seed=11, gap=0.0015)
    joints = sc(g, bm, 0.5, 1.0)
    gr = wood_grain(g, SIDING_N, bd, seed=3)
    weather = {"fresh": 0.02, "chalked": 0.05, "peeling": 0.07}[state]
    h = add(g, sc(g, gr, 0.0, weather), mul(g, joints, prof))
    h = add(g, sc(g, n(g, PERLIN, scale=64), 0.0, 0.008), h)
    big = n(g, CLOUDS2, seed=5, scale=2)
    var = g.blend(sc(g, bd, 0.35, 0.65), sc(g, big, 0.3, 0.7), "overlay", opacity=0.5)
    var = g.blend(sc(g, n(g, PERLIN, seed=9, scale=32), 0.4, 0.6), var, "overlay", opacity=0.5)
    base = g.gmap(var, [(0.0, shade(paint, -0.06)), (0.5, paint), (1.0, shade(paint, 0.04))])
    cove = g.levels(prof, in_low=0.25, in_high=0.97, out_low=1.0, out_high=0.0)
    grime = mul(g, cove, remap(g, big, 0.2, 0.9))
    base = tint(g, base, dirt, grime, {"fresh": 0.3, "chalked": 0.55, "peeling": 0.6}[state])
    rough = add(g, sc(g, grime, 0.0, 0.1), g.gray({"fresh": 0.45, "chalked": 0.86, "peeling": 0.8}[state]))
    return base, h, rough, bd, gr, big, prof


@material("siding_white_fresh", "1943", 2.0, 0.015, "Wood siding",
          "1x6 drop (novelty) siding, 5-1/4 in (133 mm) exposure, 15 courses per 2.0 m tile, staggered butt joints; "
          "freshly painted white, sRGB ~215 (not pure white), semi-gloss.")
def siding_white_fresh(g):
    base, h, r, *_ = siding(g, "#dad8d1", "#a19c91", "fresh")
    return finish(g, base, h, r, 0.0, 0.015, 2.0, ao_radius=4.0, ao_strength=0.1)


@material("siding_white_weathered", "1943", 2.0, 0.015, "Wood siding",
          "The same white drop siding after years of sun and fog: chalked matte paint, rain-washed streaks, grain telegraphing.")
def siding_white_weathered(g):
    base, h, r, bd, gr, big, prof = siding(g, "#d0cdc5", "#8f8a7f", "chalked")
    streak = n(g, G_LEAKS, drip_length=96.0)
    base = tint(g, base, "#aaa69c", inv(g, streak), 0.35)
    base = tint(g, base, "#bdb9af", remap(g, gr, 0.55, 1.0), 0.45)
    base = tint(g, base, "#e0ded8", remap(g, big, 0.7, 1.0), 0.25)  # chalky bloom
    return finish(g, base, h, r, 0.0, 0.015, 2.0, ao_radius=4.0, ao_strength=0.1)


@material("siding_white_peeling", "1943", 2.0, 0.015, "Wood siding",
          "White drop siding with paint failing along the grain, exposing silver-grey weathered wood; paint edges stand proud.")
def siding_white_peeling(g):
    base, h, r, bd, gr, big, prof = siding(g, "#cfccc3", "#8a8579", "peeling")
    patches = remap(g, n(g, CLOUDS2, seed=4, scale=2), 0.3, 0.8)
    peel_src = g.blend(sc(g, gr, 0.0, 0.25), sc(g, patches, 0.0, 0.75), "add")
    peel = thresh(g, peel_src, 0.82, 0.015)  # 1 = bare wood (~30%), in patches with edges ragged along the grain
    wood = g.gmap(gr, [(0, "#6c6860"), (0.55, "#8c887e"), (1, "#a39e93")])
    base = over(g, wood, base, peel)
    h = sub(g, sc(g, peel, 0.0, 0.05), add(g, sc(g, gr, 0.0, 0.04), h))  # bare wood sits below the paint
    r = over(g, g.gray(0.9), r, peel)
    return finish(g, base, h, r, 0.0, 0.015, 2.0, ao_radius=4.0, ao_strength=0.1)


@material("siding_cream_1967", "1967", 2.0, 0.015, "Wood siding",
          "Drop siding repainted 1960s cream, #E8E0C8 base, lightly weathered satin finish.")
def siding_cream_1967(g):
    base, h, r, *_ = siding(g, "#e8e0c8", "#9c9481", "fresh")
    return finish(g, base, h, add(g, g.gray(0.1), r), 0.0, 0.015, 2.0, ao_radius=4.0, ao_strength=0.1)


@material("pine_boards_weathered", "both", 2.1, 0.012, "Wood siding",
          "Unpainted 1x6 pine boards (140 mm face), 15 per 2.1 m tile with narrow gaps, weathered silver-grey with raised grain and checks.")
def pine_boards_weathered(g):
    N = 15
    butt, bd = rows(g, N, seed=23, gap=0.002)
    r_ = ramp(g, N)
    # ~6 mm gap between rows of 140 mm boards
    rowgap = curve(g, r_, [(0.0, 0.0), (0.02, 0.0), (0.03, 1.0), (0.97, 1.0), (0.98, 0.0), (1.0, 0.0)])
    gap = mul(g, butt, rowgap)
    edge = curve(g, r_, [(0.0, 0.6), (0.04, 0.95), (0.5, 1.0), (0.96, 0.95), (1.0, 0.6)])  # eased board edges
    gr = wood_grain(g, N, bd, seed=8, strength=8.0)
    chk = thresh(g, n(g, ANISO, seed=9, X_Amount=2, Y_Amount=90, smoothness=0.0, disorder=0.4), 0.94, 0.02)
    checks = inv(g, mul(g, chk, thresh(g, n(g, CLOUDS2, seed=12, scale=3), 0.5, 0.1)))  # 0 in a check
    h = mul(g, mul(g, edge, sc(g, gap, 0.2, 1.0)), sc(g, gr, 0.82, 1.0))
    h = sub(g, sc(g, inv(g, checks), 0.0, 0.25), h)
    tone = sc(g, bd, 0.3, 0.7)
    big = n(g, CLOUDS2, seed=2, scale=2)
    v = g.blend(gr, tone, "overlay", opacity=0.6)
    v = g.blend(sc(g, big, 0.3, 0.7), v, "overlay", opacity=0.4)
    base = g.gmap(v, [(0, "#5e5a52"), (0.35, "#7a766c"), (0.65, "#959085"), (1, "#aaa598")])
    base = tint(g, base, "#7b6c58", remap(g, big, 0.65, 1.0), 0.35)  # brown where the grey has not set in
    base = tint(g, base, "#3e3b36", inv(g, checks), 0.7)
    base = tint(g, base, "#2b2925", inv(g, gap), 0.9)
    rough = add(g, sc(g, inv(g, gr), 0.0, 0.06), g.gray(0.86))
    return finish(g, base, h, rough, 0.0, 0.012, 2.1, ao_radius=5.0, ao_strength=0.15)


# ---------------------------------------------------------------------------------------------
# roofing


@material("tar_paper_roofing", "both", 1.73, 0.006, "Roofing",
          "Near-black asphalt-saturated rolled roofing, 36 in rolls laid with 34 in (864 mm) exposure: two courses per 1.73 m tile, "
          "lap seams sealed with a bead of roofing cement; wrinkles, dust and sun-faded patches.")
def tar_paper_roofing(g):
    r_ = ramp(g, 2)
    # each sheet rises slightly toward its lower edge, which laps over the course below (a 2-3 mm step)
    prof = curve(g, r_, [(0.0, 0.62), (0.015, 0.75), (0.03, 0.62), (0.5, 0.45), (0.96, 0.36), (1.0, 0.3)])
    bead = curve(g, r_, [(0.0, 0.0), (0.012, 1.0), (0.04, 0.0), (1.0, 0.0)])
    wr = n(g, CREASED, seed=3, scale=2, warp_intensity=0.4)
    h = add(g, sc(g, wr, 0.0, 0.08), prof)
    h = add(g, sc(g, n(g, PERLIN, scale=64), 0.0, 0.03), h)
    big = n(g, CLOUDS2, seed=6, scale=2)
    v = g.blend(sc(g, n(g, GAUSS, scale=64), 0.4, 0.6), sc(g, big, 0.35, 0.65), "overlay")
    base = g.gmap(v, [(0, "#1f1e1c"), (0.5, "#2a2826"), (1, "#36332f")])
    base = tint(g, base, "#4c4944", remap(g, big, 0.6, 1.0), 0.6)  # sun-faded, dusty
    base = tint(g, base, "#5b5751", thresh(g, cells(g, 200), 0.93, 0.03), 0.5)  # sand dusting
    base = tint(g, base, "#191817", bead, 0.8)
    rough = over(g, g.gray(0.5), add(g, sc(g, big, 0.0, 0.15), g.gray(0.72)), bead)
    return finish(g, base, h, rough, 0.0, 0.006, 1.73, ao_radius=3.0, ao_strength=0.06, normal_boost=2.5)


@material("asphalt_shingle_green_1967", "1967", 1.524, 0.008, "Roofing",
          "Green mineral-surfaced three-tab asphalt shingles (base ~#56704C), 12 in tabs and 5 in (127 mm) exposure: "
          "5 tabs x 12 courses per 1.524 m tile, half-tab offset each course.")
def asphalt_shingle_green(g):
    slot, tabs, _ = bond(g, 5, 12, 0.02, 0.0, seed=4)  # slot: 0 in the cut-outs between tabs
    r_ = ramp(g, 12)
    prof = curve(g, r_, [(0.0, 1.0), (0.03, 0.92), (0.97, 0.55), (1.0, 0.5)])  # thick butt edge at the bottom of each course
    gran = cells(g, 220, seed=2)
    h = mul(g, prof, sc(g, slot, 0.35, 1.0))
    h = add(g, sc(g, gran, 0.0, 0.05), h)
    big = n(g, CLOUDS2, seed=8, scale=2)
    v = g.blend(sc(g, tabs, 0.42, 0.58), sc(g, gran, 0.2, 0.8), "overlay", opacity=0.8)
    v = g.blend(sc(g, big, 0.4, 0.6), v, "overlay", opacity=0.5)
    base = g.gmap(v, [(0, "#3a4d34"), (0.35, "#4d6544"), (0.5, "#56704c"), (0.7, "#62795a"), (1, "#7b8a6f")])
    base = tint(g, base, "#262723", thresh(g, cells(g, 200, seed=5), 0.95, 0.02), 0.7)  # dark granules
    base = tint(g, base, "#232420", inv(g, slot), 0.8)
    base = tint(g, base, "#7d7b6d", remap(g, big, 0.72, 1.0), 0.35)  # granule loss
    return finish(g, base, h, add(g, sc(g, gran, 0.0, 0.08), g.gray(0.82)), 0.0, 0.008, 1.524, ao_radius=4.0, ao_strength=0.12)


def corrugated(g):
    w = n(g, TILEGEN, x_amount=14, y_amount=1, pattern=WAVE)  # 2-2/3 in pitch: 14 corrugations in 0.95 m
    spangle = cells(g, 90, seed=1)
    big = n(g, CLOUDS2, seed=3, scale=2)
    return w, spangle, big


@material("galvanized_corrugated_clean", "both", 0.95, 0.013, "Roofing",
          "Galvanized corrugated steel sheet, 2-2/3 in (68 mm) pitch, 1/2 in deep: 14 corrugations per 0.95 m tile; zinc spangle and mild dulling.")
def galvanized_corrugated_clean(g):
    w, sp, big = corrugated(g)
    h = add(g, sc(g, sp, 0.0, 0.004), w)
    v = g.blend(sc(g, sp, 0.4, 0.6), sc(g, big, 0.35, 0.65), "overlay")
    base = g.gmap(v, [(0, "#a3a6a6"), (0.5, "#b5b8b8"), (1, "#c3c5c4")])
    dull = remap(g, n(g, G_GALV, balance=0.5), 0.4, 0.9)
    base = tint(g, base, "#9c9f9e", dull, 0.5)
    rough = add(g, sc(g, sp, 0.0, 0.12), add(g, sc(g, dull, 0.0, 0.25), g.gray(0.28)))
    return finish(g, base, h, rough, 0.95, 0.013, 0.95, ao_radius=10.0, ao_strength=0.25, ao_floor=0.6, normal_boost=1.0)


@material("galvanized_corrugated_rusted", "both", 0.95, 0.013, "Roofing",
          "The same corrugated sheet after decades on the coast: zinc gone in patches, rust bleeding down the valleys.")
def galvanized_corrugated_rusted(g):
    w, sp, big = corrugated(g)
    rust_src = mul(g, n(g, G_RUST), sc(g, inv(g, w), 0.55, 1.0))
    rust_src = mul(g, rust_src, inv(g, n(g, G_LEAKS, drip_length=110.0)))
    rust = thresh(g, inv(g, rust_src), 0.66, 0.1)  # 1 = rusted
    flake = fbm(g, seed=30)
    h = add(g, sc(g, mul(g, rust, flake), 0.0, 0.03), w)
    v = g.blend(sc(g, sp, 0.4, 0.6), sc(g, big, 0.35, 0.65), "overlay")
    zinc = g.gmap(v, [(0, "#8f9291"), (0.5, "#a2a5a4"), (1, "#b2b4b3")])
    rc = g.gmap(flake, [(0, "#3f2519"), (0.4, "#5f3420"), (0.7, "#7f4527"), (1, "#9a5a31")])
    base = over(g, rc, zinc, rust)
    rough = over(g, sc(g, flake, 0.75, 0.95), add(g, sc(g, sp, 0.0, 0.12), g.gray(0.42)), rust)
    metal = over(g, g.gray(0.0), g.gray(0.9), rust)
    return finish(g, base, h, rough, metal, 0.013, 0.95, ao_radius=10.0, ao_strength=0.25, ao_floor=0.55, normal_boost=1.0)


# ---------------------------------------------------------------------------------------------
# masonry


def concrete_base(g, tone="#a29e96", seed=0):
    gc = n(g, G_CONCRETE, seed=seed)
    pores = thresh(g, cells(g, 180, seed=seed + 3), 0.94, 0.02)
    fine = n(g, GAUSS, seed=seed + 1, scale=64)
    big = n(g, CLOUDS2, seed=seed + 2, scale=2)
    v = g.blend(sc(g, fine, 0.4, 0.6), gc, "overlay", opacity=0.7)
    v = g.blend(sc(g, big, 0.35, 0.65), v, "overlay", opacity=0.6)
    base = g.gmap(v, [(0, shade(tone, -0.22)), (0.5, tone), (1, shade(tone, 0.12))])
    base = tint(g, base, shade(tone, -0.45), pores, 0.6)
    h = sub(g, sc(g, pores, 0.0, 0.25), add(g, sc(g, fine, 0.0, 0.15), sc(g, gc, 0.35, 0.65)))
    rough = add(g, sc(g, gc, 0.0, 0.12), g.gray(0.8))
    return base, h, rough, big, gc


@material("concrete_smooth", "both", 2.0, 0.003, "Masonry",
          "Steel-troweled concrete for foundations and sidewalks, aged grey, fine air voids; 2.0 m tile, no joints so it suits walls and walks.")
def concrete_smooth(g):
    base, h, r, big, gc = concrete_base(g)
    return finish(g, base, h, r, 0.0, 0.003, 2.0, ao_radius=3.0, ao_strength=0.08, ao_floor=0.6)


@material("concrete_stained", "both", 2.0, 0.003, "Masonry",
          "Aged concrete with water marks, rust drips and oil and soil stains.")
def concrete_stained(g):
    base, h, r, big, gc = concrete_base(g, "#9d988f", seed=10)
    moist = n(g, MOIST, seed=3)
    base = tint(g, base, "#7d786f", remap(g, inv(g, moist), 0.6, 0.95), 0.35)
    base = tint(g, base, "#85735f", thresh(g, inv(g, n(g, G_LEAKS, drip_length=80.0)), 0.75, 0.1), 0.25)
    oil = g.blur(thresh(g, g.warp(cells(g, 12, seed=7), n(g, PERLIN, seed=8, scale=16), 2.0), 0.975, 0.01), 3.0)  # a few oil drips
    base = tint(g, base, "#5d5953", oil, 0.3)
    r = over(g, g.gray(0.6), r, oil, 0.4)
    return finish(g, base, h, r, 0.0, 0.003, 2.0, ao_radius=3.0, ao_strength=0.08, ao_floor=0.6)


@material("concrete_cracked", "both", 2.0, 0.008, "Masonry",
          "Weathered concrete with a settlement-crack network, dirt packed in the cracks and spalled edges.")
def concrete_cracked(g):
    base, h, r, big, gc = concrete_base(g, "#9a958c", seed=20)
    c = cracks(g, scale_=6, width=0.065, seed=31, amount=0.75)
    near = g.blur(c, 6.0)
    base = tint(g, base, "#87817a", remap(g, near, 0.02, 0.3), 0.5)
    base = tint(g, base, "#3c3833", c, 0.9)
    h = sub(g, sc(g, c, 0.0, 0.8), sc(g, h, 0.2, 1.0))
    r = over(g, g.gray(0.95), r, c)
    return finish(g, base, h, r, 0.0, 0.008, 2.0, ao_radius=3.0, ao_strength=0.2, ao_floor=0.3)


@material("concrete_block", "both", 1.6256, 0.012, "Masonry",
          "8x8x16 in concrete (cinder) block, 3/8 in mortar, running bond: 4 blocks x 8 courses per 1.626 m tile; tooled concave joints.")
def concrete_block(g):
    m, blocks, bev = bond(g, 4, 8, 0.006, 0.006, seed=6)
    face = cells(g, 200, seed=2)
    pores = thresh(g, face, 0.88, 0.04)
    big = n(g, CLOUDS2, seed=4, scale=2)
    h = mul(g, sc(g, m, 0.3, 1.0), sc(g, remap(g, bev, 0.0, 0.25), 0.9, 1.0))
    h = sub(g, sc(g, pores, 0.0, 0.08), add(g, sc(g, face, 0.0, 0.04), h))
    v = g.blend(sc(g, blocks, 0.4, 0.6), sc(g, face, 0.3, 0.7), "overlay")
    v = g.blend(sc(g, big, 0.4, 0.6), v, "overlay", opacity=0.5)
    blk = g.gmap(v, [(0, "#686560"), (0.5, "#82807a"), (1, "#97948d")])
    blk = tint(g, blk, "#4e4c48", pores, 0.6)
    mortar = g.gmap(sc(g, n(g, GAUSS, scale=64), 0.3, 0.7), [(0, "#aaa69c"), (1, "#bdb8ac")])
    base = over(g, blk, mortar, m)
    base = tint(g, base, "#76726b", remap(g, inv(g, n(g, G_LEAKS, drip_length=90.0)), 0.4, 1.0), 0.3)
    return finish(g, base, h, add(g, sc(g, face, 0.0, 0.08), g.gray(0.86)), 0.0, 0.012, 1.6256, ao_radius=4.0, ao_strength=0.2)


@material("red_brick", "both", 1.2192, 0.01, "Masonry",
          "Common red brick, 8 x 2-1/4 in with 3/8 in mortar (8 in = 3 courses), running bond: 6 bricks x 18 courses per 1.219 m tile.")
def red_brick(g):
    m, bricks, bev = bond(g, 6, 18, 0.008, 0.02, seed=12)
    chips = thresh(g, n(g, CRYSTAL, seed=2, scale=48), 0.85, 0.05)
    pits = thresh(g, cells(g, 230, seed=3), 0.93, 0.03)
    big = n(g, CLOUDS2, seed=5, scale=2)
    h = mul(g, sc(g, m, 0.25, 1.0), sc(g, remap(g, bev, 0.0, 0.2), 0.8, 1.0))
    h = sub(g, add(g, sc(g, pits, 0.0, 0.08), sc(g, mul(g, chips, inv(g, remap(g, bev, 0.0, 0.5))), 0.0, 0.3)), h)
    v = g.blend(sc(g, n(g, GAUSS, seed=4, scale=48), 0.35, 0.65), sc(g, bricks, 0.15, 0.85), "overlay", opacity=0.7)
    br = g.gmap(v, [(0, "#5e2a20"), (0.3, "#7a3528"), (0.55, "#8e4230"), (0.8, "#9f5038"), (1, "#a8604a")])
    br = tint(g, br, "#4d2a22", pits, 0.5)
    br = tint(g, br, "#7d6a5c", remap(g, big, 0.75, 1.0), 0.3)  # efflorescence and dust
    mortar = g.gmap(sc(g, n(g, GAUSS, scale=64), 0.3, 0.7), [(0, "#948e82"), (1, "#aca597")])
    base = over(g, br, mortar, m)
    return finish(g, base, h, add(g, sc(g, inv(g, m), 0.0, 0.06), g.gray(0.84)), 0.0, 0.01, 1.2192, ao_radius=4.0, ao_strength=0.2)


# ---------------------------------------------------------------------------------------------
# ground


def asphalt(g, state, seed=0):
    agg = cells(g, 180, seed=seed)  # 10-12 mm aggregate on a 2 m tile
    agg2 = cells(g, 90, seed=seed + 1)
    big = n(g, CLOUDS2, seed=seed + 2, scale=2)
    fine = n(g, GAUSS, seed=seed + 3, scale=64)
    expose = {"fresh": 0.97, "worn": 0.72, "cracked": 0.68}[state]
    stones = thresh(g, g.blend(agg, agg2, "max"), expose, 0.04)
    v = g.blend(sc(g, fine, 0.4, 0.6), sc(g, big, 0.3, 0.7), "overlay")
    if state == "fresh":
        binder = g.gmap(v, [(0, "#252422"), (0.5, "#2e2d2b"), (1, "#383633")])
        stone = g.gmap(agg, [(0, "#3d3b38"), (1, "#55524d")])
    else:
        binder = g.gmap(v, [(0, "#3b3a37"), (0.5, "#4a4845"), (1, "#57544f")])
        stone = g.gmap(agg, [(0, "#6d6962"), (0.5, "#88837a"), (1, "#a09a8f")])
    base = over(g, stone, binder, stones)
    h = add(g, sc(g, stones, 0.0, 0.35), sc(g, fine, 0.3, 0.5))
    rough = over(g, g.gray(0.75), g.gray(0.68 if state == "fresh" else 0.88), stones)
    return base, h, rough, big, stones


@material("asphalt_fresh", "1967", 2.0, 0.004, "Ground",
          "Fresh dense-graded asphalt paving: dark binder (sRGB ~45, not black) with 3/8-1/2 in aggregate barely showing; 2.0 m tile.")
def asphalt_fresh(g):
    base, h, r, big, st = asphalt(g, "fresh", seed=1)
    return finish(g, base, h, r, 0.0, 0.004, 2.0, ao_radius=2.0, ao_strength=0.1, ao_floor=0.5)


@material("asphalt_worn", "both", 2.0, 0.006, "Ground",
          "Asphalt after years of traffic and sun: grey oxidised binder, exposed aggregate, oil drips.")
def asphalt_worn(g):
    base, h, r, big, st = asphalt(g, "worn", seed=11)
    oil = g.blur(thresh(g, g.warp(cells(g, 10, seed=9), n(g, PERLIN, seed=10, scale=16), 2.0), 0.965, 0.01), 3.0)  # drips from parked trucks
    base = tint(g, base, "#2f2e2b", oil, 0.5)
    base = tint(g, base, "#686458", remap(g, big, 0.7, 1.0), 0.3)
    r = over(g, g.gray(0.6), r, oil, 0.7)
    return finish(g, base, h, r, 0.0, 0.006, 2.0, ao_radius=2.0, ao_strength=0.12, ao_floor=0.45)


@material("asphalt_cracked", "both", 2.0, 0.012, "Ground",
          "Worn asphalt with block and alligator cracking, sand and dirt in the cracks.")
def asphalt_cracked(g):
    base, h, r, big, st = asphalt(g, "cracked", seed=21)
    c = cracks(g, scale_=12, width=0.055, seed=41, amount=0.8, radius=3.0)
    base = tint(g, base, "#5e574b", remap(g, g.blur(c, 4.0), 0.05, 0.4), 0.35)
    base = tint(g, base, "#1f1d1b", c, 0.9)
    h = sub(g, sc(g, c, 0.0, 0.9), sc(g, h, 0.2, 1.0))
    r = over(g, g.gray(0.95), r, c)
    return finish(g, base, h, r, 0.0, 0.012, 2.0, ao_radius=3.0, ao_strength=0.25, ao_floor=0.3)


def soil(g, light, mid, dark, seed=0):
    big = n(g, CLOUDS2, seed=seed, scale=2)
    fine = n(g, GAUSS, seed=seed + 1, scale=64)
    grit = cells(g, 230, seed=seed + 2)
    v = g.blend(sc(g, fine, 0.4, 0.6), sc(g, big, 0.25, 0.75), "overlay")
    v = g.blend(sc(g, grit, 0.35, 0.65), v, "overlay", opacity=0.6)
    base = g.gmap(v, [(0, dark), (0.5, mid), (1, light)])
    pebbles = thresh(g, cells(g, 120, seed=seed + 3), 0.96, 0.015)
    base = tint(g, base, shade(light, 0.1), pebbles, 0.6)
    h = add(g, sc(g, pebbles, 0.0, 0.2), add(g, sc(g, grit, 0.0, 0.06), sc(g, fine, 0.2, 0.35)))
    return base, h, big, fine, pebbles


@material("dirt_road_rutted", "both", 4.0, 0.12, "Ground",
          "Unpaved sandy-loam camp road: two wheel ruts 1.6 m apart (truck track) running along V, crowned centre, pebbles; 4.0 m tile.")
def dirt_road_rutted(g):
    base, hs, big, fine, peb = soil(g, "#a48c6a", "#8a7356", "#6c5940", seed=3)
    x = ramp(g, 1, horizontal=True)
    # ruts at 0.3 and 0.7 of the width, ~0.35 m wide, with spoil berms
    prof = curve(g, x, [(0.0, 0.55), (0.18, 0.58), (0.25, 0.62), (0.3, 0.2), (0.35, 0.62), (0.42, 0.62), (0.5, 0.66),
                        (0.58, 0.62), (0.65, 0.62), (0.7, 0.2), (0.75, 0.62), (0.82, 0.58), (1.0, 0.55)])
    prof = g.dwarp(prof, n(g, PERLIN, seed=2, scale=3), 6.0, angle=0.0)
    rut = remap(g, inv(g, prof), 0.4, 0.75)
    tread = mul(g, rut, n(g, STRIPES, Stripes=60, Width=0.3, Softness=0.6, Shift=0))
    h = add(g, sc(g, hs, 0.0, 0.08), add(g, sc(g, tread, 0.0, 0.03), prof))
    base = tint(g, base, "#6a5841", rut, 0.45)  # compacted, damper soil in the ruts
    base = tint(g, base, "#b49d7b", remap(g, big, 0.7, 1.0), 0.3)
    rough = add(g, sc(g, inv(g, rut), 0.0, 0.06), g.gray(0.9))
    return finish(g, base, h, rough, 0.0, 0.12, 4.0, ao_radius=8.0, ao_strength=0.12, ao_floor=0.55, normal_boost=1.0)


@material("parade_ground_packed", "both", 4.0, 0.01, "Ground",
          "Packed tan sandy parade ground, rolled flat and drilled on: fine grit, small pebbles, faint boot scuffs; 4.0 m tile.")
def parade_ground_packed(g):
    base, h, big, fine, peb = soil(g, "#c2ac88", "#b09a78", "#94805f", seed=13)
    scuff = remap(g, strands(g, seed=3, warp=20.0, count=60, smooth=0.5), 0.6, 1.0)
    base = tint(g, base, "#c8b392", scuff, 0.3)
    return finish(g, base, h, add(g, sc(g, fine, 0.0, 0.05), g.gray(0.9)), 0.0, 0.01, 4.0, ao_radius=3.0, ao_strength=0.1, ao_floor=0.6)


@material("sand_dune_loose", "both", 2.0, 0.03, "Ground",
          "Loose pale Monterey Bay dune sand with wind ripples ~10 cm apart (20 per 2.0 m tile), asymmetric ripple profile, sparse dark grains.")
def sand_dune_loose(g):
    r_ = ramp(g, 20)
    rip = curve(g, r_, [(0.0, 0.3), (0.25, 0.95), (0.35, 1.0), (0.6, 0.75), (1.0, 0.3)])
    rip = g.warp(rip, n(g, PERLIN, seed=4, scale=3), 3.0)
    rip = g.dwarp(rip, n(g, CLOUDS2, seed=2, scale=2), 10.0, angle=0.25)
    grains = cells(g, 256, seed=5)
    big = n(g, CLOUDS2, seed=6, scale=2)
    h = add(g, sc(g, grains, 0.0, 0.04), sc(g, rip, 0.0, 0.85))
    v = g.blend(sc(g, grains, 0.3, 0.7), sc(g, big, 0.4, 0.6), "overlay")
    v = g.blend(sc(g, rip, 0.42, 0.58), v, "overlay", opacity=0.6)
    base = g.gmap(v, [(0, "#a8987a"), (0.5, "#c7b796"), (1, "#d6c8a8")])
    base = tint(g, base, "#5a5248", thresh(g, grains, 0.97, 0.01), 0.6)  # dark mineral grains
    return finish(g, base, h, add(g, sc(g, grains, 0.0, 0.05), g.gray(0.92)), 0.0, 0.03, 2.0, ao_radius=6.0, ao_strength=0.1, ao_floor=0.65)


@material("sand_beach_wet", "both", 2.0, 0.008, "Ground",
          "Wet beach sand below the swash line: darker, smoothed, with a thin glossy water film in the low spots and faint swash marks.")
def sand_beach_wet(g):
    grains = cells(g, 256, seed=7)
    big = n(g, CLOUDS2, seed=8, scale=2)
    swash = n(g, CLOUDS3, seed=9, scale=2)
    film = thresh(g, inv(g, swash), 0.55, 0.15)
    h = add(g, sc(g, grains, 0.0, 0.05), sc(g, swash, 0.0, 0.6))
    v = g.blend(sc(g, grains, 0.35, 0.65), sc(g, big, 0.4, 0.6), "overlay")
    base = g.gmap(v, [(0, "#6f6250"), (0.5, "#85775f"), (1, "#978a72")])
    base = tint(g, base, "#655a4a", film, 0.4)
    base = tint(g, base, "#37332e", thresh(g, grains, 0.97, 0.01), 0.5)
    rough = over(g, g.gray(0.12), sc(g, grains, 0.4, 0.55), film)
    return finish(g, base, h, rough, 0.0, 0.008, 2.0, ao_radius=4.0, ao_strength=0.06, ao_floor=0.7)


@material("grass_dry_ground", "both", 2.0, 0.04, "Ground",
          "Summer-dry California annual grass flattened over sandy soil: tangled straw blades in random directions, bare patches.")
def grass_dry_ground(g):
    base, hs, big, fine, peb = soil(g, "#8e7c5f", "#75644b", "#5a4c39", seed=17)
    blades = None
    # thin straw blades ~10-25 cm long, ~2-4 mm wide, lying in four directions; integer matrices keep the tile seamless
    for i, mat in enumerate([None, [0.0, -1.0, 1.0, 0.0], [1.0, 1.0, 0.0, 1.0], [1.0, 0.0, 1.0, 1.0]]):
        a = n(g, ANISO, seed=40 + i, X_Amount=12, Y_Amount=360, smoothness=0.15, disorder=0.6)
        if mat is not None:
            t = g.node("transformation", matrix=mat, offset=[0.0, 0.0])
            a = g.link(a, t, "input")
        a = g.warp(remap(g, a, 0.72, 1.0), n(g, PERLIN, seed=50 + i, scale=12), 2.0)
        blades = a if blades is None else g.blend(a, blades, "max")
    cover = thresh(g, n(g, CLOUDS2, seed=4, scale=3), 0.32, 0.15)
    dense = remap(g, n(g, PERLIN, seed=9, scale=4), 0.2, 0.8)
    straw = mul(g, blades, cover)
    under = mul(g, sc(g, g.blur(blades, 2.0), 0.0, 1.0), cover)  # matted litter under the top blades
    tone = g.gmap(g.blend(sc(g, n(g, PERLIN, seed=6, scale=24), 0.3, 0.7), sc(g, dense, 0.3, 0.7), "overlay"),
                  [(0, "#7d6a45"), (0.4, "#a58c58"), (0.7, "#bba170"), (1, "#c7b183")])
    base = over(g, g.color("#6e5e43"), base, remap(g, under, 0.1, 0.5), 0.7)
    base = over(g, tone, base, straw)
    base = tint(g, base, "#6f6e4c", mul(g, straw, remap(g, big, 0.7, 1.0)), 0.35)  # a little green-grey left
    h = add(g, sc(g, straw, 0.0, 0.5), add(g, sc(g, under, 0.0, 0.3), sc(g, hs, 0.0, 0.3)))
    return finish(g, base, h, add(g, sc(g, inv(g, straw), 0.0, 0.05), g.gray(0.86)), 0.0, 0.04, 2.0, ao_radius=3.0, ao_strength=0.25, ao_floor=0.35)


# ---------------------------------------------------------------------------------------------
# interiors


@material("pine_floorboards", "both", 1.98, 0.004, "Interiors",
          "1x4 tongue-and-groove pine flooring, 3-1/4 in (82.5 mm) face: 24 boards per 1.98 m tile, staggered joints, "
          "oiled and waxed, amber with darker latewood, worn traffic paths.")
def pine_floorboards(g):
    N = 24
    gap, bd = rows(g, N, seed=31, gap=0.0012)
    r_ = ramp(g, N)
    edge = curve(g, r_, [(0.0, 0.7), (0.03, 0.97), (0.5, 1.0), (0.97, 0.97), (1.0, 0.7)])
    gr = wood_grain(g, N, bd, seed=5, strength=10.0)
    knots = n(g, TILEGEN, seed=3, x_amount=5, y_amount=N, pattern=BELL, scale=0.35, scale_random=0.5,
              position_random=[0.8, 0.0], random_mask=0.85, pattern_size=[0.6, 1.0])
    h = mul(g, mul(g, edge, sc(g, gap, 0.2, 1.0)), sc(g, gr, 0.92, 1.0))
    v = g.blend(gr, sc(g, bd, 0.3, 0.7), "overlay", opacity=0.6)
    base = g.gmap(v, [(0, "#6b4524"), (0.35, "#8b5f34"), (0.65, "#a47544"), (1, "#b78a55")])
    base = tint(g, base, "#5a3a1f", remap(g, knots, 0.2, 0.9), 0.85)
    wear = remap(g, n(g, CLOUDS2, seed=7, scale=2), 0.55, 0.95)
    base = tint(g, base, "#a98b67", wear, 0.3)
    base = tint(g, base, "#2e2219", inv(g, gap), 0.9)
    rough = add(g, sc(g, wear, 0.0, 0.25), sc(g, gr, 0.38, 0.48))
    return finish(g, base, h, rough, 0.0, 0.004, 1.98, ao_radius=3.0, ao_strength=0.15)


@material("linoleum_tile_1960s", "1967", 1.8288, 0.0015, "Interiors",
          "9x9 in (229 mm) resilient floor tiles of the 1950s-60s in a two-colour checkerboard (marbled beige and grey-green): "
          "8 x 8 tiles per 1.829 m tile; waxed, scuffed, dirt in the joints.")
def linoleum_tile_1960s(g):
    a = n(g, TILEGEN, x_amount=8, y_amount=8, pattern=SQUARE, interstice=[0.0015, 0.0015, 0.0, 0.0], checker_mask=True)
    alltiles = n(g, TILEGEN, x_amount=8, y_amount=8, pattern=SQUARE, interstice=[0.0015, 0.0015, 0.0, 0.0], luminance_random=0.3)
    joint = n(g, TILEGEN, x_amount=8, y_amount=8, pattern=SQUARE, interstice=[0.0015, 0.0015, 0.0, 0.0])
    marble = g.warp(n(g, ANISO, seed=2, X_Amount=6, Y_Amount=64, smoothness=0.7), n(g, PERLIN, seed=3, scale=8), 8.0)
    mv = g.blend(sc(g, marble, 0.3, 0.7), sc(g, alltiles, 0.2, 0.8), "overlay", opacity=0.5)
    beige = g.gmap(mv, [(0, "#a89a80"), (0.5, "#c5b89c"), (1, "#d3c8b0")])
    green = g.gmap(mv, [(0, "#6f7a68"), (0.5, "#88927f"), (1, "#a0a895")])
    base = over(g, green, beige, thresh(g, a, 0.5, 0.05))
    base = tint(g, base, "#3d3a34", inv(g, joint), 0.8)
    scuff = remap(g, strands(g, seed=4, warp=24.0, count=40, smooth=0.6), 0.75, 1.0)
    base = tint(g, base, "#5d5850", scuff, 0.25)
    h = mul(g, sc(g, joint, 0.3, 1.0), sc(g, n(g, PERLIN, scale=4), 0.95, 1.0))
    rough = add(g, sc(g, scuff, 0.0, 0.25), add(g, sc(g, inv(g, joint), 0.0, 0.4), g.gray(0.32)))
    return finish(g, base, h, rough, 0.0, 0.0015, 1.8288, ao_radius=2.0, ao_strength=0.15, normal_boost=3.0)


@material("painted_plywood", "both", 2.4384, 0.003, "Interiors",
          "Fir plywood panels, 4 x 8 ft, painted pale institutional grey-green (flat enamel): two sheet widths per 2.438 m tile, "
          "sheet joints at the tile edges and centre, rotary-cut grain telegraphing through the paint.")
def painted_plywood(g):
    sheets = n(g, TILEGEN, x_amount=2, y_amount=1, pattern=SQUARE, interstice=[0.0015, 0.0015, 0.0, 0.0])
    joint = thresh(g, sheets, 0.004, 0.003)
    gr = g.warp(n(g, ANISO, seed=6, X_Amount=2, Y_Amount=48, smoothness=0.8, rotate=True), n(g, PERLIN, seed=7, scale=4), 14.0)
    big = n(g, CLOUDS2, seed=8, scale=2)
    h = mul(g, sc(g, joint, 0.2, 1.0), sc(g, gr, 0.9, 1.0))
    v = g.blend(sc(g, gr, 0.45, 0.55), sc(g, big, 0.4, 0.6), "overlay")
    base = g.gmap(v, [(0, "#99a28b"), (0.5, "#a9b29a"), (1, "#b7bfa8")])
    base = tint(g, base, "#4c4e44", inv(g, joint), 0.8)
    base = tint(g, base, "#8e917f", remap(g, big, 0.75, 1.0), 0.3)
    return finish(g, base, h, add(g, sc(g, big, 0.0, 0.1), g.gray(0.6)), 0.0, 0.003, 2.4384, ao_radius=2.0, ao_strength=0.15)


# ---------------------------------------------------------------------------------------------
# fabrics


def cloth(g, threads, colors, seed=0, gap=0.12, shape=0.55):
    w = weave(g, threads, gap=gap, shape=shape)
    fibers = n(g, ANISO, seed=seed, X_Amount=8, Y_Amount=256, smoothness=0.3, disorder=0.3)
    big = n(g, CLOUDS2, seed=seed + 1, scale=2)
    folds = n(g, CREASED, seed=seed + 2, scale=2, warp_intensity=0.3)
    h = add(g, sc(g, folds, 0.0, 0.25), sc(g, w, 0.0, 0.75))
    v = g.blend(sc(g, w, 0.35, 0.65), sc(g, big, 0.3, 0.7), "overlay", opacity=0.6)
    v = g.blend(sc(g, fibers, 0.4, 0.6), v, "overlay", opacity=0.5)
    base = g.gmap(v, [(0, colors[0]), (0.5, colors[1]), (1, colors[2])])
    return base, h, w, big, folds


@material("canvas_tent_od", "both", 0.5, 0.002, "Fabrics",
          "Olive-drab cotton duck tent canvas (OD shade 7 family), plain weave ~1.6 mm thread pitch (about 320 threads per 0.5 m tile), "
          "sun-faded patches, water marks and mildew specks.")
def canvas_tent_od(g):
    base, h, w, big, folds = cloth(g, 320, ["#4a4733", "#5d5a40", "#6d6a4d"], seed=1)
    base = tint(g, base, "#77735a", remap(g, big, 0.65, 1.0), 0.45)  # sun fading
    base = tint(g, base, "#423f2d", thresh(g, inv(g, n(g, MOIST, seed=2)), 0.6, 0.1), 0.35)  # water marks
    base = tint(g, base, "#2f2e25", thresh(g, cells(g, 160, seed=3), 0.975, 0.01), 0.5)  # mildew specks
    return finish(g, base, h, add(g, sc(g, w, 0.0, 0.06), g.gray(0.88)), 0.0, 0.002, 0.5, ao_radius=2.0, ao_strength=0.2, ao_floor=0.55)


@material("canvas_truck_cover_od", "both", 0.5, 0.002, "Fabrics",
          "Heavier olive-drab duck for truck bows and covers: greener OD, road dust settled in the folds, grease smudges.")
def canvas_truck_cover_od(g):
    base, h, w, big, folds = cloth(g, 280, ["#45482f", "#56593b", "#66694a"], seed=11, gap=0.1, shape=0.6)
    dust = mul(g, sc(g, inv(g, folds), 0.6, 1.0), remap(g, n(g, CLOUDS3, seed=4, scale=2), 0.35, 1.0))
    base = tint(g, base, "#7f7a5f", dust, 0.3)  # road dust settled on the tops of the folds, sun-faded
    stain = thresh(g, n(g, G_SPOTS), 0.55, 0.15)  # small oil and grease spots
    base = tint(g, base, "#33322a", stain, 0.35)
    return finish(g, base, h, add(g, sc(g, dust, 0.0, 0.06), g.gray(0.86)), 0.0, 0.002, 0.5, ao_radius=2.0, ao_strength=0.2, ao_floor=0.55)


@material("cotton_duck_sack", "both", 0.5, 0.0015, "Fabrics",
          "Natural unbleached cotton duck for laundry and mail sacks, plain weave, slightly soiled with handling grime.")
def cotton_duck_sack(g):
    base, h, w, big, folds = cloth(g, 320, ["#b2a88f", "#c4baa1", "#d0c7b0"], seed=21)
    soil_ = remap(g, mul(g, n(g, CLOUDS3, seed=6, scale=2), sc(g, inv(g, folds), 0.5, 1.0)), 0.35, 0.8)
    base = tint(g, base, "#8f8570", soil_, 0.4)
    base = tint(g, base, "#7c705b", thresh(g, n(g, G_SPOTS), 0.3, 0.2), 0.4)
    return finish(g, base, h, g.gray(0.9), 0.0, 0.0015, 0.5, ao_radius=2.0, ao_strength=0.2, ao_floor=0.6)


@material("burlap_sandbag", "1943", 0.3, 0.004, "Fabrics",
          "Coarse open-weave jute burlap for sandbags, ~2.5 mm thread pitch (about 120 threads per 0.3 m tile), hairy fibres, "
          "sand showing through the gaps and dusted on top.")
def burlap_sandbag(g):
    w = weave(g, 120, gap=0.3, shape=0.35)
    hair = strands(g, seed=2, warp=16.0, count=200)
    big = n(g, CLOUDS2, seed=3, scale=2)
    holes = thresh(g, w, 0.06, 0.04)  # 0 where the sand shows
    v = g.blend(sc(g, w, 0.3, 0.7), sc(g, n(g, GAUSS, seed=4, scale=64), 0.3, 0.7), "overlay", opacity=0.6)
    jute = g.gmap(v, [(0, "#6f5c3e"), (0.5, "#93794f"), (1, "#a98f63")])
    jute = tint(g, jute, "#4e3f29", remap(g, inv(g, w), 0.35, 1.0), 0.65)  # yarn edges and the under-passes
    jute = tint(g, jute, "#b09e77", remap(g, hair, 0.8, 1.0), 0.2)
    sand = g.gmap(cells(g, 256, seed=5), [(0, "#8b7a5c"), (1, "#a79676")])
    base = over(g, jute, sand, holes)
    base = tint(g, base, "#b3a27f", remap(g, big, 0.65, 1.0), 0.35)
    h = add(g, sc(g, hair, 0.0, 0.1), sc(g, w, 0.0, 0.9))
    return finish(g, base, h, g.gray(0.93), 0.0, 0.004, 0.3, ao_radius=2.0, ao_strength=0.25, ao_floor=0.35)


@material("wool_blanket_od", "both", 0.5, 0.002, "Fabrics",
          "Olive-drab wool blanket, felted weave hidden under a fuzzy nap, pilling and lint.")
def wool_blanket_od(g):
    w = weave(g, 200, gap=0.02, shape=0.8)
    fuzz = strands(g, seed=3, warp=24.0, count=256, smooth=0.4)
    pills = thresh(g, cells(g, 120, seed=4), 0.9, 0.05)
    big = n(g, CLOUDS2, seed=5, scale=2)
    v = g.blend(sc(g, fuzz, 0.3, 0.7), sc(g, w, 0.45, 0.55), "overlay")
    v = g.blend(sc(g, big, 0.4, 0.6), v, "overlay", opacity=0.6)
    base = g.gmap(v, [(0, "#3f3c2d"), (0.5, "#545039"), (1, "#686349")])
    base = tint(g, base, "#6e6a54", pills, 0.4)
    h = add(g, sc(g, pills, 0.0, 0.3), add(g, sc(g, fuzz, 0.0, 0.4), sc(g, w, 0.0, 0.2)))
    return finish(g, base, h, g.gray(0.96), 0.0, 0.002, 0.5, ao_radius=2.0, ao_strength=0.15, ao_floor=0.6)


# ---------------------------------------------------------------------------------------------
# metal and glass

OD_PAINT = "#555a3b"  # lusterless olive drab (FS 34087 family), approximate


def od_paint(g, seed=0):
    peel = n(g, GAUSS, seed=seed, scale=64)  # spray orange-peel
    big = n(g, CLOUDS2, seed=seed + 1, scale=2)
    dust = remap(g, n(g, CLOUDS3, seed=seed + 2, scale=2), 0.55, 0.95)
    v = g.blend(sc(g, peel, 0.45, 0.55), sc(g, big, 0.35, 0.65), "overlay")
    base = g.gmap(v, [(0, "#4b5034"), (0.5, OD_PAINT), (1, "#636848")])
    base = tint(g, base, "#7d7660", dust, 0.3)
    h = sc(g, peel, 0.45, 0.55)
    rough = add(g, sc(g, dust, 0.0, 0.1), g.gray(0.66))
    return base, h, rough, big


@material("od_painted_steel", "both", 1.0, 0.0005, "Metal and glass",
          "Olive-drab lusterless enamel on vehicle sheet steel (approx. FS 34087), fine spray texture, road dust; 1.0 m tile.")
def od_painted_steel(g):
    base, h, r, big = od_paint(g)
    return finish(g, base, h, r, 0.0, 0.0005, 1.0, ao=g.gray(1.0), normal_boost=4.0)


@material("od_painted_steel_chipped", "both", 1.0, 0.001, "Metal and glass",
          "The same olive-drab steel, chipped through to red-oxide primer and bare steel, with rust blooms at the chips.")
def od_painted_steel_chipped(g):
    base, h, r, big = od_paint(g, seed=10)
    rf = n(g, G_RUST)
    chip_src = mul(g, n(g, CRYSTAL, seed=3, scale=24), rf)
    primer = thresh(g, chip_src, 0.2, 0.01)  # ~7% chipped to the red-oxide primer
    steel = thresh(g, chip_src, 0.27, 0.01)  # ~2.5% through to bare steel
    rust = mul(g, thresh(g, g.blur(primer, 4.0), 0.35, 0.15), remap(g, rf, 0.5, 1.0))
    base = tint(g, base, "#7a3c2a", primer)
    base = tint(g, base, "#66402b", rust, 0.6)
    base = tint(g, base, "#77746e", steel)
    h = sub(g, add(g, sc(g, primer, 0.0, 0.3), sc(g, steel, 0.0, 0.3)), add(g, h, g.gray(0.4)))
    r = over(g, g.gray(0.75), r, primer)
    r = over(g, g.gray(0.4), r, steel)
    return finish(g, base, h, r, steel, 0.001, 1.0, ao_radius=2.0, ao_strength=0.1, ao_floor=0.7, normal_boost=3.0)


@material("galvanized_steel_can", "both", 0.6, 0.002, "Metal and glass",
          "Hot-dip galvanized sheet for garbage cans: large zinc spangle, dulled grey patina, scuffs and dents; 0.6 m tile.")
def galvanized_steel_can(g):
    sp = cells(g, 48, seed=2)
    big = n(g, CLOUDS2, seed=3, scale=2)
    patina = remap(g, n(g, G_GALV_S), 0.3, 0.8)
    scratches = remap(g, n(g, ANISO, seed=4, X_Amount=2, Y_Amount=200, smoothness=0.1), 0.85, 1.0)
    dents = n(g, LIQUID, seed=5)
    v = g.blend(sc(g, sp, 0.4, 0.6), sc(g, big, 0.4, 0.6), "overlay")
    base = g.gmap(v, [(0, "#9da09f"), (0.5, "#b0b3b2"), (1, "#bfc1bf")])
    base = tint(g, base, "#8e9190", patina, 0.5)
    base = tint(g, base, "#6f6a60", mul(g, remap(g, inv(g, big), 0.6, 1.0), patina), 0.4)  # grime
    rough = add(g, sc(g, sp, 0.0, 0.15), add(g, sc(g, patina, 0.0, 0.3), g.gray(0.25)))
    rough = over(g, g.gray(0.2), rough, scratches, 0.5)
    h = sub(g, sc(g, scratches, 0.0, 0.05), dents)
    return finish(g, base, h, rough, 0.95, 0.002, 0.6, ao=g.gray(1.0))


@material("rusty_steel", "both", 1.0, 0.004, "Metal and glass",
          "Heavily rusted mild steel plate: dark brown scale, orange bloom, pitting and flaking, a few spots of bare metal.")
def rusty_steel(g):
    rf = n(g, G_RUST)
    fs = fbm(g, seed=40)
    pits = thresh(g, cells(g, 160, seed=3), 0.92, 0.03)
    flakes = thresh(g, n(g, CRYSTAL, seed=4, scale=12), 0.7, 0.04)
    v = g.blend(sc(g, fs, 0.3, 0.7), rf, "overlay")
    base = g.gmap(v, [(0, "#3a2219"), (0.3, "#52301f"), (0.6, "#714027"), (0.85, "#8e5530"), (1, "#a4693a")])
    base = tint(g, base, "#2c1d16", pits, 0.6)
    bare = thresh(g, inv(g, rf), 0.88, 0.04)
    base = tint(g, base, "#5f5a54", bare)
    h = add(g, sc(g, flakes, 0.0, 0.25), sub(g, sc(g, pits, 0.0, 0.3), sc(g, fs, 0.2, 0.6)))
    rough = over(g, g.gray(0.45), sc(g, rf, 0.78, 0.95), bare)
    return finish(g, base, h, rough, sc(g, bare, 0.0, 0.85), 0.004, 1.0, ao_radius=3.0, ao_strength=0.15)


@material("chain_link_mesh", "both", 0.5747, 0.004, "Metal and glass",
          "Galvanized chain-link fence, 2 in (50.8 mm) diamond, 9-gauge (3.8 mm) wire: 8 x 8 diamonds per 0.575 m tile. "
          "RGBA basecolor: alpha is the wire (cut-out).")
def chain_link_mesh(g):
    s1 = n(g, STRIPES, Stripes=8, Width=0.075, Softness=0.5, Shift=8)
    s2 = g.xform(s1, sx=-1.0, sy=1.0)  # mirrored: the other diagonal
    wire = g.blend(s1, s2, "max")
    alpha = thresh(g, wire, 0.25, 0.15)
    crossings = mul(g, s1, n(g, TILEGEN, x_amount=8, y_amount=8, pattern=BELL, checker_mask=True))  # over/under
    h = add(g, sc(g, crossings, 0.0, 0.2), sc(g, wire, 0.0, 0.8))
    zinc = g.gmap(sc(g, cells(g, 200, seed=1), 0.3, 0.7), [(0, "#8f9291"), (1, "#a9acab")])
    zinc = tint(g, zinc, "#7a6f60", remap(g, n(g, CLOUDS2, seed=2, scale=2), 0.7, 1.0), 0.4)
    return finish(g, zinc, h, 0.45, 0.9, 0.004, 0.5747, ao=sc(g, alpha, 0.6, 1.0), alpha=alpha)


@material("window_glass_dirty", "both", 1.0, 0.0005, "Metal and glass",
          "Old drawn window glass, slightly wavy, with dust film, rain-spot rings and streaks. RGBA basecolor: "
          "RGB is the tint, alpha the coverage (low for clean glass, higher where dirty); roughness rises with dirt.")
def window_glass_dirty(g):
    dust = remap(g, n(g, CLOUDS3, seed=2, scale=2), 0.3, 0.9)
    drops = thresh(g, cells(g, 90, seed=3), 0.9, 0.04)
    streaks = remap(g, inv(g, n(g, G_LEAKS, drip_length=120.0)), 0.3, 0.9)
    dirt = g.blend(drops, g.blend(streaks, dust, "max", opacity=0.6), "max", opacity=0.5)
    alpha = sc(g, dirt, 0.12, 0.6)
    tintc = over(g, g.color("#8e8676"), g.color("#c5cec8"), dirt)
    wave = n(g, PERLIN, seed=4, scale=4)
    h = sc(g, wave, 0.4, 0.6)
    rough = sc(g, dirt, 0.05, 0.65)
    return finish(g, tintc, h, rough, 0.0, 0.0005, 1.0, ao=g.gray(1.0), alpha=alpha, normal_boost=3.0)
