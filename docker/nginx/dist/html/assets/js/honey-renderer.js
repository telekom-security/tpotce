(function () {
  'use strict';

  var TPot = window.TPot = window.TPot || {};
  var modelApi = TPot.honeyModel;
  var PROFILE_SAMPLES = 512;
  var POT_WIDTH = 1057.3408;
  var POT_HEIGHT = 957;
  var MAX_PIXELS = 4000000;
  var profilesPromise = null;
  var copyVertex = `#version 300 es
uniform vec2 viewport;
uniform vec4 space;
uniform vec4 domain;
out vec2 point;
void main() {
  vec2 corner = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
  point = domain.xy + corner * domain.zw;
  vec2 pixel = space.xy + point * space.zw;
  gl_Position = vec4(pixel / viewport * vec2(2., -2.) + vec2(-1., 1.), 0., 1.);
}`;
  var copyFragment = `#version 300 es
precision highp float;
in vec2 point;
uniform sampler2D image;
uniform vec2 viewport;
out vec4 color;
void main() { color = texture(image, vec2(point.x / viewport.x, 1. - point.y / viewport.y)); }`;
  var honeyFragment = `#version 300 es
precision highp float;
precision highp sampler2D;
in vec2 point;
out vec4 color;
uniform sampler2D profiles;
uniform sampler2D background;
uniform sampler2D glass;
uniform vec2 viewport;
uniform vec4 space;
uniform vec4 domain;
uniform vec4 shape;
uniform vec4 parent;
uniform int kind;
uniform int row;
uniform int clipRow;
uniform float ior;
uniform float unit;
uniform float amount;
uniform vec3 absorption;
const int SAMPLES = 512;
vec2 sampleRow(int r, float t) {
  float at = clamp(t, 0., 1.) * float(SAMPLES - 1);
  int a = int(at);
  return mix(texelFetch(profiles, ivec2(a, r), 0).rg,
             texelFetch(profiles, ivec2(min(a + 1, SAMPLES - 1), r), 0).rg, fract(at));
}
vec2 glassWalls(float y) {
  float at = clamp((y - 581.5) / (957. - 581.5), 0., 1.) * 511.;
  int a = int(at);
  return mix(texelFetch(glass, ivec2(a, 0), 0).rg,
             texelFetch(glass, ivec2(min(a + 1, 511), 0), 0).rg, fract(at));
}
float hexEdge(vec2 p) {
  return min(min(p.x, 210. - p.x),
    min(min(p.y - (61. - .581 * p.x), p.y - .581 * (p.x - 105.)),
        min(244. - p.y - (61. - .581 * p.x), 244. - p.y - .581 * (p.x - 105.))));
}
float heightSquared(vec2 p) {
  if (parent.z < .5 && hexEdge(p) <= 0.) return 0.;
  if (kind == 0) {
    if (p.y <= shape.x || p.y >= shape.x + shape.y) return 0.;
    vec2 profile = sampleRow(row, (p.y - shape.x) / shape.y);
    return max(0., profile.y - (p.x - profile.x) * (p.x - profile.x));
  }
  if (kind == 1) {
    float surface = sampleRow(row, p.x / parent.x).x;
    float below = p.y - surface;
    if (below <= 0. || p.y >= parent.y) return 0.;
    float transverse;
    if (parent.z > .5) {
      if (p.y <= 581.5 || p.y >= 957.) return 0.;
      vec2 walls = glassWalls(p.y);
      float radius = (walls.y - walls.x) * .5;
      float x = (p.x - (walls.x + walls.y) * .5) / max(1., radius);
      transverse = max(0., 1. - x * x);
    } else {
      float x = (p.x - 105.) / 105.;
      transverse = (1. - .78 * x * x) * (1. - exp(-max(0., hexEdge(p)) / 3.2));
    }
    return shape.z * shape.z * transverse * (1. - exp(-below / shape.w));
  }
  vec2 delta = p - shape.xy;
  float slope = shape.x < 105. ? -.581 : .581;
  vec2 tangent = normalize(vec2(1., slope)), inward = vec2(-tangent.y, tangent.x);
  vec2 q = vec2(dot(delta, tangent) / max(.1, shape.z), dot(delta, inward) / max(.1, shape.w));
  return max(0., 1. - dot(q, q)) * 3.2 * 3.2 * amount * amount;
}
float field(vec3 p) { return p.z * p.z - heightSquared(p.xy); }
vec3 normalAt(vec3 p) {
  float d = max(.06, unit * .018);
  vec2 slope = vec2(heightSquared(p.xy + vec2(d, 0.)) - heightSquared(p.xy - vec2(d, 0.)),
                    heightSquared(p.xy + vec2(0., d)) - heightSquared(p.xy - vec2(0., d))) / (2. * d);
  return normalize(vec3(-slope, 2. * p.z));
}
float rectangle(vec2 p, vec2 center, vec2 size, float feather) {
  vec2 edge = abs(p - center) - size;
  return 1. - smoothstep(-feather, feather, max(edge.x, edge.y));
}
vec3 linear(vec3 c) {
  return mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(vec3(.04045), c));
}
vec3 environment(vec3 p, vec3 ray) {
  if (ray.z > 0.) {
    vec2 uv = ray.xy / max(ray.z, .06)
            + vec2((p.x / parent.x - .5) * .15, (p.y / parent.y - .5) * .08);
    float drop = kind == 0 ? 1. : 0.;
    float key = rectangle(uv, vec2(-.55, -.2), vec2(mix(.17, .12, drop), 1.8), mix(.13, .065, drop));
    float rim = rectangle(uv, vec2(.9, .1), vec2(.095, 1.5), .07);
    float top = rectangle(uv, vec2(0., -1.1), vec2(1.25, .16), .1);
    float glint = drop * rectangle(uv, vec2(.18, -.62), vec2(.16, .055), .035);
    return vec3(.34, .24, .12) + key * vec3(5.5, 5.15, 4.65) * mix(1., 1.5, drop)
         + rim * vec3(3.6, 3.8, 4.) * mix(1., 1.2, drop) + top * vec3(2.1, 1.65, 1.25)
         + glint * vec3(4.5, 4.3, 3.9);
  }
  float plane = -unit * 3.5;
  vec2 hit = p.xy + ray.xy * (plane - p.z) / min(ray.z, -.04);
  vec2 uv = (space.xy + hit * space.zw) / viewport;
  vec3 scene = linear(texture(background, vec2(uv.x, 1. - uv.y)).rgb);
  float window = .55 + .45 * exp(-pow(ray.x * 1.8 + .25, 2.));
  return scene * .7 + window * vec3(.72, .62, .43);
}
float fresnel(float ci, float ct, float ni, float nt) {
  float s = (ni * ci - nt * ct) / max(ni * ci + nt * ct, 1e-5);
  float p = (nt * ci - ni * ct) / max(nt * ci + ni * ct, 1e-5);
  return .5 * (s * s + p * p);
}
float exitDistance(vec3 start, vec3 ray) {
  float previous = 0.;
  float next = unit * .0008;
  for (int step = 0; step < 112; step++) {
    if (field(start + ray * next) >= 0.) {
      for (int refine = 0; refine < 7; refine++) {
        float mid = (previous + next) * .5;
        if (field(start + ray * mid) < 0.) previous = mid; else next = mid;
      }
      return (previous + next) * .5;
    }
    previous = next;
    next += min(unit * .09, unit * .006 + next * .15);
  }
  return -1.;
}
vec3 shadeHoney(vec3 entry) {
  vec3 incident = vec3(0., 0., -1.);
  if (ior <= 1.0001) return environment(entry, incident) * exp(-absorption * (2. * entry.z / unit));
  vec3 surface = normalAt(entry);
  vec3 ray = refract(incident, surface, 1. / ior);
  float reflected = fresnel(max(0., dot(-incident, surface)), max(0., dot(-ray, surface)), 1., ior);
  vec3 light = reflected * environment(entry, reflect(incident, surface));
  vec3 energy = vec3(1. - reflected);
  vec3 p = entry - surface * (unit * .0002);
  for (int bounce = 0; bounce < 4; bounce++) {
    float distance = exitDistance(p, ray);
    if (distance < 0.) break;
    energy *= exp(-absorption * distance / unit);
    p += ray * distance;
    vec3 outward = normalAt(p);
    vec3 escaped = refract(ray, -outward, ior);
    if (dot(escaped, escaped) > .5) {
      float reflected = fresnel(max(0., dot(ray, outward)), max(0., dot(escaped, outward)), ior, 1.);
      light += energy * (1. - reflected) * environment(p, escaped);
      energy *= reflected;
      if (max(energy.r, max(energy.g, energy.b)) < .003) break;
    }
    ray = reflect(ray, outward);
    p -= outward * (unit * .0002);
  }
  return light;
}
vec3 toSRGB(vec3 c) {
  vec3 mapped = max(c, 0.) / (1. + .43 * max(c, 0.));
  return mix(12.92 * mapped, 1.055 * pow(mapped, vec3(1. / 2.4)) - .055, step(vec3(.0031308), mapped));
}
vec4 photograph(vec2 p) {
  if (parent.z < .5 && hexEdge(p) <= 0.) return vec4(0.);
  if (clipRow >= 0 && p.y >= sampleRow(clipRow, p.x / parent.x).x) return vec4(0.);
  float h2 = heightSquared(p);
  if (h2 <= .00001) return vec4(0.);
  return vec4(clamp(toSRGB(shadeHoney(vec3(p, sqrt(h2)))), 0., 1.), 1.);
}
void main() {
  vec2 pixel = vec2(dFdx(point.x), dFdy(point.y));
  vec4 sum = photograph(point + pixel * vec2(-.36, -.16))
           + photograph(point + pixel * vec2(.16, -.36))
           + photograph(point + pixel * vec2(.36, .16))
           + photograph(point + pixel * vec2(-.16, .36));
  if (sum.a <= 0.) discard;
  color = vec4(sum.rgb / sum.a, sum.a * .25);
}`;

  function fail(message) {
    throw new Error(message);
  }

  function json(url) {
    return fetch(url, { credentials: 'same-origin' }).then(function (response) {
      if (!response.ok) fail('Honig-Asset konnte nicht geladen werden: ' + response.status);
      return response.json();
    });
  }

  function loadImage(url) {
    return new Promise(function (resolve, reject) {
      var image = new Image();
      image.onload = function () { resolve(image); };
      image.onerror = function () { reject(new Error('Honig-SVG konnte nicht geladen werden: ' + url)); };
      image.src = url;
    });
  }

  function loadElementImage(image, url) {
    if (image.getAttribute('src') === url && image.complete && image.naturalWidth) {
      return Promise.resolve();
    }
    return new Promise(function (resolve, reject) {
      image.onload = resolve;
      image.onerror = function () { reject(new Error('Honig-SVG konnte nicht geladen werden: ' + url)); };
      image.src = url;
    });
  }

  function loadProfiles() {
    if (!profilesPromise) {
      profilesPromise = json('assets/honey/profiles.json').then(function (bank) {
        if (!modelApi || typeof modelApi.readFamilies !== 'function') fail('Honigmodell ist nicht verf\u00fcgbar.');
        return modelApi.readFamilies(bank);
      }).catch(function (error) {
        profilesPromise = null;
        throw error;
      });
    }
    return profilesPromise;
  }

  function makeProgram(gl, vertexSource, fragmentSource) {
    var program = gl.createProgram();
    if (!program) fail('WebGL-Programm konnte nicht erstellt werden.');
    [[gl.VERTEX_SHADER, vertexSource], [gl.FRAGMENT_SHADER, fragmentSource]].forEach(function (item) {
      var shader = gl.createShader(item[0]);
      if (!shader) fail('WebGL-Shader konnte nicht erstellt werden.');
      gl.shaderSource(shader, item[1]);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
        var message = gl.getShaderInfoLog(shader);
        gl.deleteShader(shader);
        gl.deleteProgram(program);
        fail('WebGL-Shaderfehler: ' + message);
      }
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    });
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      var linkError = gl.getProgramInfoLog(program);
      gl.deleteProgram(program);
      fail('WebGL-Programmfehler: ' + linkError);
    }
    return { program: program, locations: Object.create(null) };
  }

  function Renderer(canvas, assets) {
    this.canvas = canvas;
    this.assets = assets;
    this.gl = canvas.getContext('webgl2', {
      alpha: true,
      antialias: false,
      preserveDrawingBuffer: false
    });
    if (!this.gl) fail('WebGL 2 ist in diesem Browser nicht verf\u00fcgbar.');
    try {
      this.maxTextureSize = this.gl.getParameter(this.gl.MAX_TEXTURE_SIZE);
      this.maxRows = Math.min(512, this.maxTextureSize);
      if (this.maxTextureSize < PROFILE_SAMPLES || this.maxRows < 1) {
        fail('Die Grafikkarte unterst\u00fctzt die ben\u00f6tigte Honig-Profilaufl\u00f6sung nicht.');
      }
      this.honey = makeProgram(this.gl, copyVertex, honeyFragment);
      this.copy = makeProgram(this.gl, copyVertex, copyFragment);
      this.background = this.texture();
      this.foreground = this.texture();
      this.profiles = this.texture();
      this.glass = this.texture();
      this.gl.bindTexture(this.gl.TEXTURE_2D, this.profiles);
      this.gl.texStorage2D(this.gl.TEXTURE_2D, 1, this.gl.RG32F, PROFILE_SAMPLES, this.maxRows);
      this.gl.bindTexture(this.gl.TEXTURE_2D, this.glass);
      this.gl.texStorage2D(this.gl.TEXTURE_2D, 1, this.gl.RG32F, PROFILE_SAMPLES, 1);
      this.baseCanvas = document.createElement('canvas');
      this.frontCanvas = document.createElement('canvas');
      this.baseContext = this.baseCanvas.getContext('2d');
      this.frontContext = this.frontCanvas.getContext('2d');
      if (!this.baseContext || !this.frontContext) fail('2D-Kontext f\u00fcr Honig-Ebenen nicht verf\u00fcgbar.');
      this.profileData = new Float32Array(PROFILE_SAMPLES * this.maxRows * 2);
      this.layoutData = null;
      this.ratio = 0;
      this.gl.enable(this.gl.BLEND);
      this.gl.blendFunc(this.gl.SRC_ALPHA, this.gl.ONE_MINUS_SRC_ALPHA);
      this.gl.clearColor(0, 0, 0, 0);
      this.makeGlassTexture();
      this.checkError('WebGL-Ressourcen');
    } catch (error) {
      this.destroy(false);
      throw error;
    }
  }

  Renderer.prototype.texture = function () {
    var gl = this.gl;
    var texture = gl.createTexture();
    if (!texture) fail('WebGL-Textur konnte nicht erstellt werden.');
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return texture;
  };

  Renderer.prototype.makeGlassTexture = function () {
    var gl = this.gl;
    var path = new Path2D(this.assets.geometry.glassPath);
    var canvas = document.createElement('canvas');
    var ctx = canvas.getContext('2d');
    var data = new Float32Array(PROFILE_SAMPLES * 2);
    for (var i = 0; i < PROFILE_SAMPLES; i++) {
      var y = 581.5 + (957 - 581.5) * i / (PROFILE_SAMPLES - 1);
      for (var side = 0; side < 2; side++) {
        var a = side ? 528 : 230;
        var b = side ? 830 : 528;
        for (var n = 0; n < 13; n++) {
          var mid = (a + b) / 2;
          var inside = ctx.isPointInPath(path, mid, y);
          if (inside === !!side) a = mid;
          else b = mid;
        }
        data[i * 2 + side] = (a + b) / 2;
      }
    }
    gl.bindTexture(gl.TEXTURE_2D, this.glass);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, PROFILE_SAMPLES, 1, gl.RG, gl.FLOAT, data);
  };

  Renderer.prototype.checkError = function (stage) {
    var error = this.gl.getError();
    if (error !== this.gl.NO_ERROR) fail(stage + ' fehlgeschlagen (WebGL ' + error + ').');
  };

  Renderer.prototype.layout = function (layout) {
    this.layoutData = layout;
    var gl = this.gl;
    var width = layout.width;
    var height = layout.height;
    if (!(width > 0 && height > 0)) return false;
    var maxDimension = Math.min(this.maxTextureSize, gl.getParameter(gl.MAX_RENDERBUFFER_SIZE));
    var ratio = Math.min(
      window.devicePixelRatio || 1,
      2,
      Math.sqrt(MAX_PIXELS / (width * height)),
      maxDimension / width,
      maxDimension / height
    );
    var pixelWidth = Math.max(1, Math.floor(width * ratio));
    var pixelHeight = Math.max(1, Math.floor(height * ratio));
    if (pixelWidth * pixelHeight > MAX_PIXELS) {
      var scale = Math.sqrt(MAX_PIXELS / (pixelWidth * pixelHeight));
      pixelWidth = Math.max(1, Math.floor(pixelWidth * scale));
      pixelHeight = Math.max(1, Math.floor(pixelHeight * scale));
    }
    [this.canvas, this.baseCanvas, this.frontCanvas].forEach(function (layer) {
      if (layer.width !== pixelWidth) layer.width = pixelWidth;
      if (layer.height !== pixelHeight) layer.height = pixelHeight;
    });
    this.ratio = pixelWidth / width;
    this.drawSceneImages();
    gl.viewport(0, 0, pixelWidth, pixelHeight);
    return true;
  };

  function hexPath(ctx, box) {
    var w = box.width, h = box.height;
    ctx.beginPath();
    ctx.moveTo(box.x + w / 2, box.y);
    ctx.lineTo(box.x + w, box.y + h / 4);
    ctx.lineTo(box.x + w, box.y + h * 0.75);
    ctx.lineTo(box.x + w / 2, box.y + h);
    ctx.lineTo(box.x, box.y + h * 0.75);
    ctx.lineTo(box.x, box.y + h / 4);
    ctx.closePath();
  }

  Renderer.prototype.drawSceneImages = function () {
    var layout = this.layoutData;
    var ratio = this.ratio;
    var base = this.baseContext;
    var front = this.frontContext;
    base.setTransform(ratio, 0, 0, ratio, 0, 0);
    front.setTransform(ratio, 0, 0, ratio, 0, 0);
    base.clearRect(0, 0, layout.width, layout.height);
    front.clearRect(0, 0, layout.width, layout.height);
    layout.cells.forEach(function (cell) {
      hexPath(base, cell.outer);
      base.fillStyle = cell.edge;
      base.fill();
      hexPath(base, cell.inner);
      base.fillStyle = cell.inside;
      base.fill();
    });
    if (layout.includePot) {
      base.drawImage(this.assets.base, layout.logo.x, layout.logo.y, layout.logo.width, layout.logo.height);
      front.drawImage(this.assets.front, layout.logo.x, layout.logo.y, layout.logo.width, layout.logo.height);
    }
    var gl = this.gl;
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.bindTexture(gl.TEXTURE_2D, this.background);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, this.baseCanvas);
    gl.bindTexture(gl.TEXTURE_2D, this.foreground);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, this.frontCanvas);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    this.checkError('Honig-Ebenen');
  };

  Renderer.prototype.use = function (shader) {
    this.gl.useProgram(shader.program);
    this.active = shader;
  };

  Renderer.prototype.location = function (name) {
    var shader = this.active;
    if (!(name in shader.locations)) {
      shader.locations[name] = this.gl.getUniformLocation(shader.program, name);
    }
    return shader.locations[name];
  };

  Renderer.prototype.v2 = function (name, x, y) {
    this.gl.uniform2f(this.location(name), x, y);
  };

  Renderer.prototype.v4 = function (name, values) {
    this.gl.uniform4fv(this.location(name), values);
  };

  Renderer.prototype.f = function (name, value) {
    this.gl.uniform1f(this.location(name), value);
  };

  Renderer.prototype.i = function (name, value) {
    this.gl.uniform1i(this.location(name), value);
  };

  Renderer.prototype.bind = function (texture, index, name) {
    var gl = this.gl;
    gl.activeTexture(gl.TEXTURE0 + index);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    this.i(name, index);
  };

  Renderer.prototype.profile = function (sample, data, rows) {
    if (rows.count >= this.maxRows) fail('Zu viele Honigk\u00f6rper f\u00fcr die unterst\u00fctzte Texturgr\u00f6\u00dfe.');
    var row = rows.count++;
    for (var i = 0; i < PROFILE_SAMPLES; i++) {
      var values = sample(i / (PROFILE_SAMPLES - 1));
      var offset = (row * PROFILE_SAMPLES + i) * 2;
      data[offset] = values[0];
      data[offset + 1] = values[1];
    }
    return row;
  };

  Renderer.prototype.draw = function (frame, model, includePot) {
    var gl = this.gl;
    var layout = this.layoutData;
    if (!layout || !(layout.width > 0 && layout.height > 0)) return;
    gl.clear(gl.COLOR_BUFFER_BIT);
    var width = layout.width, height = layout.height;
    this.use(this.copy);
    this.v2('viewport', width, height);
    this.v4('space', [0, 0, 1, 1]);
    this.v4('domain', [0, 0, width, height]);
    this.bind(this.background, 0, 'image');
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    var rows = { count: 0 };
    var draws = [];
    var logoSpace = [layout.logo.x, layout.logo.y, layout.logo.scale, layout.logo.scale];
    var logoParent = [POT_WIDTH, POT_HEIGHT, 1, 0];
    var renderer = this;
    if (includePot) {
      var potRow = this.profile(function (t) {
        return [frame.potSurface(t * POT_WIDTH), 0];
      }, this.profileData, rows);
      draws.push({
        kind: 1, row: potRow, space: logoSpace, parent: logoParent,
        domain: [235, 581.5, 600, 375.5], shape: [0, 0, 65, 4], unit: 48, clip: -1, amount: 1
      });
      frame.spoon.lobes.forEach(function (drop) { renderer.addDrop(draws, rows, drop, false, logoSpace, logoParent); });
      frame.spoon.falls.forEach(function (drop) { renderer.addDrop(draws, rows, drop, true, logoSpace, logoParent); });
      frame.spoon.impacts.forEach(function (drop) { renderer.addDrop(draws, rows, drop, true, logoSpace, logoParent); });
      frame.spoon.returns.forEach(function (drop) { renderer.addDrop(draws, rows, drop, true, logoSpace, logoParent); });
    }
    frame.cells.forEach(function (cell, index) {
      var cellLayout = layout.cells[index];
      if (!cellLayout) return;
      var space = [cellLayout.inner.x, cellLayout.inner.y, cellLayout.scaleX, cellLayout.scaleY];
      var parent = [210, 244, 0, 0];
      if (cell.fill <= 0.001 && cell.edge <= 0.001 && !cell.drips.length && !cell.falls.length && !cell.patches.length) return;
      var row = renderer.profile(function (t) { return [cell.surface(t * 210), 0]; }, renderer.profileData, rows);
      if (cell.fill > 0.001 || cell.edge > 0.001) {
        draws.push({
          kind: 1, row: row, space: space, parent: parent,
          domain: [0, 0, 210, 244], shape: [0, 0, 48, 5], unit: 30, clip: -1, amount: 1
        });
      }
      cell.drips.forEach(function (drop) { renderer.addDrop(draws, rows, drop, false, space, parent, row); });
      cell.falls.forEach(function (drop) { renderer.addDrop(draws, rows, drop, true, space, parent, row); });
      cell.patches.forEach(function (patch) {
        if (patch.strength <= 0.025) return;
        draws.push({
          kind: 2, row: row, space: space, parent: parent,
          domain: [patch.x - 10, patch.y - 9, 20, 18],
          shape: [patch.x, patch.y, 6.5, 2], unit: 3.2, clip: -1, amount: patch.strength
        });
      });
    });
    this.use(this.honey);
    this.v2('viewport', width, height);
    this.bind(this.profiles, 0, 'profiles');
    if (rows.count) {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, PROFILE_SAMPLES, rows.count,
        gl.RG, gl.FLOAT, this.profileData.subarray(0, rows.count * PROFILE_SAMPLES * 2));
    }
    this.bind(this.background, 1, 'background');
    this.bind(this.glass, 2, 'glass');
    gl.uniform3fv(this.location('absorption'), [0.075, 0.32, 1.17]);
    this.f('ior', 1.4);
    draws.forEach(function (draw) {
      renderer.i('kind', draw.kind);
      renderer.i('row', draw.row);
      renderer.i('clipRow', draw.clip);
      renderer.v4('space', draw.space);
      renderer.v4('domain', draw.domain);
      renderer.v4('shape', draw.shape);
      renderer.v4('parent', draw.parent);
      renderer.f('unit', draw.unit);
      renderer.f('amount', draw.amount);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    });
    this.use(this.copy);
    this.v2('viewport', width, height);
    this.v4('space', [0, 0, 1, 1]);
    this.v4('domain', [0, 0, width, height]);
    this.bind(this.foreground, 0, 'image');
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    this.checkError('Honig-Rendering');
  };

  Renderer.prototype.addDrop = function (draws, rows, drop, fallen, space, parent, clipRow) {
    var body = drop.body;
    if (!body || body.length < 0.4) return;
    var width = body.width * 1.08 + Math.abs(body.bend || 0);
    var row = this.profile(function (t) {
      var bendPower = body.bendPower === undefined ? 2 : body.bendPower;
      var x = body.x + (body.bend || 0) * Math.pow(1 - t, bendPower);
      return [x, body.radius2(t)];
    }, this.profileData, rows);
    draws.push({
      kind: 0, row: row, space: space, parent: parent,
      domain: [body.x - width, body.top, width * 2, body.length],
      shape: [body.top, body.length, 0, 0], unit: Math.max(1, body.width),
      clip: fallen ? clipRow : -1, amount: 1
    });
  };

  Renderer.prototype.destroy = function (lost) {
    if (lost || !this.gl) return;
    var gl = this.gl;
    [this.background, this.foreground, this.profiles, this.glass].forEach(function (texture) {
      if (texture) gl.deleteTexture(texture);
    });
    [this.honey, this.copy].forEach(function (shader) {
      if (shader && shader.program) gl.deleteProgram(shader.program);
    });
  };

  function HoneyScene(options) {
    if (!options || !options.root || !options.canvas || !options.logo) {
      throw new TypeError('Honigbereich, Canvas und Logo sind erforderlich.');
    }
    this.root = options.root;
    this.canvas = options.canvas;
    this.logo = options.logo;
    this.still = this.root.querySelector('.honey-still-dynamic');
    this.stillBase = this.still && this.still.querySelector('[data-honey-base]');
    this.stillFront = this.still && this.still.querySelector('[data-honey-front]');
    this.stillSurface = this.still && this.still.querySelector('#honey-surface');
    this.stillBoundary = this.still && this.still.querySelector('#honey-glass-boundary');
    this.onNotice = typeof options.onNotice === 'function' ? options.onNotice : function () {};
    this.reduced = !!options.reduced;
    this.visible = !document.hidden;
    this.honey = false;
    this.disposed = false;
    this.generation = 0;
    this.renderer = null;
    this.model = null;
    this.assetsPromise = null;
    this.familiesPromise = null;
    this.geometry = null;
    this.modelGeometry = null;
    this.layoutData = null;
    this.rate = null;
    this.rateNotice = null;
    this.graphicsNotice = null;
    this.cellStates = Array.prototype.map.call(this.root.querySelectorAll('.cell'), function () { return false; });
    this.cellListeners = [];
    this.raf = 0;
    this.lastFrame = 0;
    this.restoreAttempted = false;
    this.resizeObserver = typeof ResizeObserver === 'function' ? new ResizeObserver(this.layout.bind(this)) : null;
    if (this.resizeObserver) {
      this.resizeObserver.observe(this.root);
      this.resizeObserver.observe(this.logo);
      this.resizeObserver.observe(this.canvas);
    }
    this.bindCells();
    this.onResize = this.layout.bind(this);
    this.onVisibility = this.visibility.bind(this);
    this.onMotionChange = this.motionChange.bind(this);
    this.onLost = this.contextLost.bind(this);
    this.onRestored = this.contextRestored.bind(this);
    window.addEventListener('resize', this.onResize);
    document.addEventListener('visibilitychange', this.onVisibility);
    this.motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (this.motionQuery.addEventListener) this.motionQuery.addEventListener('change', this.onMotionChange);
    else this.motionQuery.addListener(this.onMotionChange);
    this.canvas.addEventListener('webglcontextlost', this.onLost);
    this.canvas.addEventListener('webglcontextrestored', this.onRestored);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(this.onResize);
    this.layout();
    if (this.reduced) this.fallback(null);
  }

  HoneyScene.prototype.bindCells = function () {
    var scene = this;
    this.root.querySelectorAll('.cell').forEach(function (cell, index) {
      var update = function (event) {
        if (event.relatedTarget && cell.contains(event.relatedTarget)) return;
        var hovered = event.type === 'pointerenter' || (event.type !== 'pointerleave' && cell.matches(':hover'));
        var focused = event.type === 'focusin' || (event.type !== 'focusout' && cell.contains(document.activeElement));
        scene.cellActive(index, hovered || focused);
      };
      cell.addEventListener('pointerenter', update);
      cell.addEventListener('pointerleave', update);
      cell.addEventListener('focusin', update);
      cell.addEventListener('focusout', update);
      scene.cellListeners.push([cell, update]);
    });
  };

  HoneyScene.prototype.cellActive = function (index, on) {
    if (this.disposed || index < 0 || index >= this.cellStates.length) return;
    this.cellStates[index] = on;
    if (this.model) this.model.setCellActive(index, on);
    if (on && !this.model && !this.reduced && !this.graphicsNotice) this.initialize();
    else if (this.model) this.layout();
  };

  HoneyScene.prototype.assets = function () {
    if (!this.assetsPromise) {
      this.assetsPromise = json('assets/honey/geometry.json').then(function (geometry) {
        if (geometry.schema !== 1 || typeof geometry.spoonPath !== 'string' ||
            typeof geometry.glassPath !== 'string' || !geometry.layers ||
            typeof geometry.layers.base !== 'string' || typeof geometry.layers.front !== 'string') {
          fail('Ung\u00fcltige Honig-Geometrie.');
        }
        return Promise.all([
          loadImage(geometry.layers.base),
          loadImage(geometry.layers.front)
        ]).then(function (images) {
          return { geometry: geometry, base: images[0], front: images[1] };
        });
      }).catch((error) => {
        this.assetsPromise = null;
        throw error;
      });
    }
    return this.assetsPromise;
  };

  HoneyScene.prototype.profiles = function () {
    if (!this.familiesPromise) {
      this.familiesPromise = loadProfiles().catch((error) => {
        this.familiesPromise = null;
        throw error;
      });
    }
    return this.familiesPromise;
  };

  HoneyScene.prototype.makeGeometry = function (assets) {
    var geometryData = assets.geometry;
    var canvas = document.createElement('canvas');
    var context = canvas.getContext('2d');
    if (!context) fail('Geometrie-Kontext f\u00fcr Honig nicht verf\u00fcgbar.');
    var spoon = new Path2D(geometryData.spoonPath);
    var glass = new Path2D(geometryData.glassPath);
    var walls = new Float32Array(PROFILE_SAMPLES * 2);
    for (var i = 0; i < PROFILE_SAMPLES; i++) {
      var y = 581.5 + (957 - 581.5) * i / (PROFILE_SAMPLES - 1);
      for (var side = 0; side < 2; side++) {
        var a = side ? 528 : 230;
        var b = side ? 830 : 528;
        for (var n = 0; n < 13; n++) {
          var mid = (a + b) / 2;
          if (context.isPointInPath(glass, mid, y) === !!side) a = mid;
          else b = mid;
        }
        walls[i * 2 + side] = (a + b) / 2;
      }
    }
    return {
      cellCount: this.cellStates.length,
      spoonRoot: function (x) {
        function edge(at) {
          for (var y = 450; y >= 150; y -= 0.5) {
            if (context.isPointInPath(spoon, at, y)) return y;
          }
          fail('Kein L\u00f6ffelansatz bei x=' + at + '.');
        }
        return Math.min(Math.min(edge(x - 16), edge(x), edge(x + 16)) - 2, 391);
      },
      wallsAt: function (y) {
        var at = Math.max(0, Math.min(1, (y - 581.5) / (957 - 581.5))) * (PROFILE_SAMPLES - 1);
        var low = Math.floor(at);
        var high = Math.min(PROFILE_SAMPLES - 1, low + 1);
        var amount = at - low;
        return [
          walls[low * 2] + (walls[high * 2] - walls[low * 2]) * amount,
          walls[low * 2 + 1] + (walls[high * 2 + 1] - walls[low * 2 + 1]) * amount
        ];
      }
    };
  };

  HoneyScene.prototype.stillPath = function (level) {
    if (!this.geometry || !this.modelGeometry || !modelApi ||
        typeof modelApi.quietSurface !== 'function') {
      fail('Ruhige Honigoberfl\u00e4che ist nicht verf\u00fcgbar.');
    }
    if (!this.stillSurface || !this.stillBoundary || !this.stillBase || !this.stillFront) {
      fail('Statisches Honig-SVG ist unvollst\u00e4ndig.');
    }
    var viewBox = this.geometry.viewBox.split(/\s+/).map(Number);
    if (viewBox.length !== 4 || !viewBox.every(Number.isFinite) || !(viewBox[2] > 0 && viewBox[3] > 0)) {
      fail('Ung\u00fcltige Honig-ViewBox.');
    }
    var left = viewBox[0];
    var right = left + viewBox[2], bottom = viewBox[1] + viewBox[3];
    var points = 256;
    var path = ['M', left, bottom, 'L', left, modelApi.quietSurface(left, level, this.modelGeometry).toFixed(2)];
    for (var index = 1; index <= points; index++) {
      var x = left + viewBox[2] * index / points;
      path.push('L', x.toFixed(2), modelApi.quietSurface(x, level, this.modelGeometry).toFixed(2));
    }
    path.push('L', right, bottom, 'Z');
    this.stillBoundary.setAttribute('d', this.geometry.glassPath);
    this.stillSurface.setAttribute('d', path.join(' '));
    return Promise.all([
      loadElementImage(this.stillBase, this.geometry.layers.base),
      loadElementImage(this.stillFront, this.geometry.layers.front)
    ]);
  };

  HoneyScene.prototype.updateStill = function () {
    if (this.disposed || this.heldLevel === undefined) return;
    var scene = this;
    this.assets().then(function (assets) {
      if (scene.disposed) return;
      scene.geometry = assets.geometry;
      if (!scene.modelGeometry) scene.modelGeometry = scene.makeGeometry(assets);
      return scene.stillPath(scene.heldLevel).then(function () {
        if (scene.disposed) return;
        scene.root.classList.add('honey-data-ready');
      });
    }).catch(function (error) {
      if (scene.disposed || scene.renderer) return;
      scene.graphicsNotice = scene.graphicsNotice || error.message;
      scene.notify();
    });
  };

  HoneyScene.prototype.layout = function () {
    if (this.disposed) return null;
    if (typeof TPot.snap === 'function') TPot.snap();
    var canvasRect = this.canvas.getBoundingClientRect();
    var rootRect = this.root.getBoundingClientRect();
    var logoRect = this.logo.getBoundingClientRect();
    var viewBox = this.geometry && this.geometry.viewBox ? this.geometry.viewBox.split(/\s+/).map(Number) : [0, 0, POT_WIDTH, 1220.0457];
    var sourceWidth = viewBox[2] || POT_WIDTH;
    var sourceHeight = viewBox[3] || 1220.0457;
    var scale = Math.min(logoRect.width / sourceWidth, logoRect.height / sourceHeight);
    var logoWidth = sourceWidth * scale;
    var logoHeight = sourceHeight * scale;
    var cells = Array.prototype.map.call(this.root.querySelectorAll('.cell'), function (cell) {
      var outerRect = cell.getBoundingClientRect();
      var inner = cell.querySelector('.cell-in');
      var innerRect = inner ? inner.getBoundingClientRect() : outerRect;
      return {
        outer: {
          x: outerRect.left - canvasRect.left,
          y: outerRect.top - canvasRect.top,
          width: outerRect.width,
          height: outerRect.height
        },
        inner: {
          x: innerRect.left - canvasRect.left,
          y: innerRect.top - canvasRect.top,
          width: innerRect.width,
          height: innerRect.height
        },
        scaleX: innerRect.width / 210,
        scaleY: innerRect.height / 244,
        edge: getComputedStyle(cell).getPropertyValue('--edge').trim(),
        inside: getComputedStyle(cell).getPropertyValue('--inside').trim()
      };
    });
    this.layoutData = {
      width: canvasRect.width,
      height: canvasRect.height,
      includePot: this.honey,
      rootX: rootRect.left - canvasRect.left,
      rootY: rootRect.top - canvasRect.top,
      logo: {
        x: logoRect.left - canvasRect.left + (logoRect.width - logoWidth) / 2,
        y: logoRect.top - canvasRect.top + (logoRect.height - logoHeight) / 2,
        width: logoWidth,
        height: logoHeight,
        scale: scale
      },
      cells: cells
    };
    if (this.renderer && this.layoutData.width > 0 && this.layoutData.height > 0) {
      try {
        this.renderer.layout(this.layoutData);
      } catch (error) {
        this.generation++;
        this.releaseRenderer(this.renderer.gl.isContextLost());
        this.fallback(error.message);
        return null;
      }
      this.startFrame();
    }
    return this.layoutData;
  };

  HoneyScene.prototype.initialize = function () {
    var scene = this;
    if (this.disposed || this.reduced || !this.visible) return Promise.resolve(false);
    if (this.renderer && this.model) {
      this.model.setHoney(this.honey);
      this.layout();
      this.startFrame();
      return Promise.resolve(true);
    }
    var token = ++this.generation;
    var activation = this.honey;
    return this.assets().then(function (assets) {
      if (scene.disposed || token !== scene.generation) return false;
      scene.geometry = assets.geometry;
      scene.layout();
      if (!scene.renderer) scene.renderer = new Renderer(scene.canvas, assets);
      return scene.profiles().then(function (families) {
        if (scene.disposed || token !== scene.generation) return false;
        if (!scene.modelGeometry) scene.modelGeometry = scene.makeGeometry(assets);
        scene.model = modelApi.create({
          families: families,
          geometry: scene.modelGeometry,
          initialLevel: scene.heldLevel
        });
        scene.model.setRate(scene.rate);
        scene.model.setHoney(activation);
        scene.cellStates.forEach(function (on, index) { scene.model.setCellActive(index, on); });
        scene.root.classList.remove('honey-fallback');
        scene.root.classList.add('honey-ready');
        scene.graphicsNotice = null;
        scene.notify();
        scene.layout();
        scene.startFrame();
        return true;
      });
    }).catch(function (error) {
      if (scene.disposed || token !== scene.generation) return false;
      scene.releaseRenderer();
      scene.fallback(error.message);
      return false;
    });
  };

  HoneyScene.prototype.notify = function () {
    this.onNotice([this.graphicsNotice, this.rateNotice].filter(Boolean).join(' ') || null);
  };

  HoneyScene.prototype.fallback = function (message) {
    this.graphicsNotice = message || null;
    this.root.classList.remove('honey-ready');
    this.root.classList.add('honey-fallback');
    this.logo.classList.remove('honey-logo-hidden');
    this.notify();
    this.updateStill();
  };

  HoneyScene.prototype.releaseRenderer = function (lost) {
    if (this.model && this.heldLevel !== undefined) this.heldLevel = this.model.frame().level;
    if (this.renderer) this.renderer.destroy(!!lost);
    this.renderer = null;
    this.model = null;
    this.stopFrame();
  };

  HoneyScene.prototype.startFrame = function () {
    if (this.raf || !this.visible || this.reduced || !this.renderer || !this.model) return;
    var scene = this;
    function frame(now) {
      scene.raf = 0;
      if (!scene.visible || scene.reduced || !scene.renderer || !scene.model) return;
      var dt = scene.lastFrame ? Math.min(0.05, Math.max(0, (now - scene.lastFrame) / 1000)) : 0;
      scene.lastFrame = now;
      scene.model.step(dt);
      var state = scene.model.frame();
      try {
        scene.renderer.draw(state, scene.model, scene.honey);
      } catch (error) {
        scene.releaseRenderer();
        scene.fallback(error.message);
        return;
      }
      if (state.busy) scene.raf = requestAnimationFrame(frame);
    }
    this.raf = requestAnimationFrame(frame);
  };

  HoneyScene.prototype.stopFrame = function () {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    this.lastFrame = 0;
  };

  HoneyScene.prototype.setHoney = function (on) {
    if (this.disposed) return Promise.resolve(false);
    this.honey = !!on;
    if (this.model) this.model.setHoney(this.honey);
    if (!this.honey) {
      this.generation++;
      if (this.model) {
        this.layout();
      } else {
        this.releaseRenderer();
        this.root.classList.remove('honey-ready', 'honey-fallback');
      }
      this.rateNotice = null;
      this.notify();
      return Promise.resolve(false);
    }
    if (this.reduced) {
      this.fallback(null);
      return Promise.resolve(false);
    }
    return this.initialize();
  };

  HoneyScene.prototype.data = function (sample) {
    var valid = sample && Number.isSafeInteger(sample.ratePerMinute) && sample.ratePerMinute >= 0 &&
      Number.isFinite(sample.receivedAt) && Number.isFinite(sample.staleAfterMs) &&
      performance.now() - sample.receivedAt <= sample.staleAfterMs;
    this.rate = valid ? sample.ratePerMinute : null;
    this.rateNotice = valid ? null : sample && (sample.reason || 'Aktivit\u00e4tswert ist unbekannt oder veraltet.') || null;
    if (this.model) {
      this.model.setRate(this.rate);
      if (valid) this.heldLevel = this.model.frame().level;
      if (!this.reduced) this.startFrame();
    } else if (valid && modelApi) {
      this.heldLevel = modelApi.activityTarget(this.rate);
    }
    if (this.reduced || this.root.classList.contains('honey-fallback')) this.updateStill();
    this.notify();
  };

  HoneyScene.prototype.attack = function (fresh, strength) {
    if (this.model && this.honey && this.visible && !this.reduced) this.model.attack(fresh, strength);
    this.startFrame();
  };

  HoneyScene.prototype.rest = function (on) {
    if (on && this.model) this.model.clearQueued();
    this.startFrame();
  };

  HoneyScene.prototype.setReduced = function (on) {
    if (this.reduced === !!on) return;
    this.reduced = !!on;
    if (this.reduced) {
      this.generation++;
      this.releaseRenderer();
      this.fallback(null);
    } else if (this.honey) {
      this.root.classList.remove('honey-fallback');
      this.initialize();
    }
  };

  HoneyScene.prototype.motionChange = function (event) {
    this.setReduced(event.matches);
  };

  HoneyScene.prototype.setVisible = function (on) {
    if (this.visible === !!on) return;
    this.visible = !!on;
    if (!this.visible) {
      this.generation++;
      if (this.model) this.model.clearQueued();
      this.stopFrame();
    } else {
      this.layout();
      if (this.honey || this.cellStates.some(Boolean)) this.initialize();
    }
  };

  HoneyScene.prototype.visibility = function () {
    this.setVisible(!document.hidden);
  };

  HoneyScene.prototype.contextLost = function (event) {
    if (event.cancelable) event.preventDefault();
    this.restoreAttempted = false;
    this.generation++;
    this.releaseRenderer(true);
    this.fallback('WebGL-Kontext verloren. Die ruhige Ansicht bleibt aktiv.');
  };

  HoneyScene.prototype.contextRestored = function () {
    if (this.restoreAttempted || this.disposed) return;
    this.restoreAttempted = true;
    if (this.honey && !this.reduced && this.visible) this.initialize();
  };

  HoneyScene.prototype.dispose = function () {
    if (this.disposed) return;
    this.disposed = true;
    this.generation++;
    this.stopFrame();
    this.releaseRenderer();
    if (this.resizeObserver) this.resizeObserver.disconnect();
    window.removeEventListener('resize', this.onResize);
    document.removeEventListener('visibilitychange', this.onVisibility);
    if (this.motionQuery.removeEventListener) this.motionQuery.removeEventListener('change', this.onMotionChange);
    else this.motionQuery.removeListener(this.onMotionChange);
    this.canvas.removeEventListener('webglcontextlost', this.onLost);
    this.canvas.removeEventListener('webglcontextrestored', this.onRestored);
    this.cellListeners.forEach(function (entry) {
      entry[0].removeEventListener('pointerenter', entry[1]);
      entry[0].removeEventListener('pointerleave', entry[1]);
      entry[0].removeEventListener('focusin', entry[1]);
      entry[0].removeEventListener('focusout', entry[1]);
    });
    this.root.classList.remove('honey-ready', 'honey-fallback');
    this.logo.classList.remove('honey-logo-hidden');
    this.onNotice(null);
  };

  TPot.HoneyScene = HoneyScene;
})();
