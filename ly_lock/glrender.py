"""Cells to pixels on the GPU.

The font is uploaded once as an atlas. Each frame uploads only the cell grid,
four bytes per cell, and a fragment shader draws every pixel the way fbcon
would: the glyph bit picks fg or bg, and the cursor XORs its rows.
"""

import os

import numpy as np

# GTK draws through EGL on Wayland. PyOpenGL has to look up GL there too.
os.environ.setdefault("PYOPENGL_PLATFORM", "egl")

from OpenGL import GL

from .console import DIRECT_RGB

ATLAS_COLS = 32

VERTEX = """
void main() {
    // One triangle that covers the whole viewport.
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

FRAGMENT = """
precision highp float;
precision highp int;
uniform sampler2D atlas;
uniform sampler2D fg_cells;
uniform sampler2D bg_cells;
uniform ivec2 cell_size;
uniform ivec2 grid;
uniform ivec2 origin;
uniform int height_px;
uniform int cursor_rows;
out vec4 color;

void main() {
    ivec2 p = ivec2(int(gl_FragCoord.x), height_px - 1 - int(gl_FragCoord.y)) - origin;
    ivec2 c = p / cell_size;
    if (p.x < 0 || p.y < 0 || c.x >= grid.x || c.y >= grid.y) {
        color = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }
    ivec4 fv = ivec4(texelFetch(fg_cells, c, 0) * 255.0 + 0.5);
    ivec4 bv = ivec4(texelFetch(bg_cells, c, 0) * 255.0 + 0.5);
    int glyph = fv.a + (bv.a & 127) * 256;
    ivec2 inner = p - c * cell_size;
    ivec2 a = ivec2((glyph % ATLAS_COLS) * cell_size.x + inner.x,
                    (glyph / ATLAS_COLS) * cell_size.y + inner.y);
    bool on = texelFetch(atlas, a, 0).r > 0.5;
    if ((bv.a & 128) != 0 && inner.y >= cell_size.y - cursor_rows) {
        on = !on;
    }
    color = vec4(vec3(on ? fv.rgb : bv.rgb) / 255.0, 1.0);
}
"""


class GLRenderer:
    """Draws a Buffer inside a Gtk.GLArea's render callback."""

    def __init__(self, font, palette, center=True):
        self.font = font
        self.center = center
        self.palette_u32 = np.array([(r << 16) | (g << 8) | b for r, g, b in palette], dtype=np.uint32)
        self.cursor_rows = 1 if font.height < 10 else 2
        self.fg_cells = None
        self.bg_cells = None
        self._fg_work = None
        self._bg_work = None
        self._tex_shape = None
        self.cells_changed = False
        self.program = None

    def update(self, buf, cursor=None):
        """Pack the buffer into the cell grids. Returns True if anything changed."""
        glyph = self.font.glyph_indices(buf.ch)
        if (buf.fg & DIRECT_RGB).all():
            fg24 = buf.fg
        else:
            fg24 = np.where(buf.fg & DIRECT_RGB, buf.fg, self.palette_u32[buf.fg & np.uint32(15)])
        if (buf.bg & DIRECT_RGB).all():
            bg24 = buf.bg
        else:
            bg24 = np.where(buf.bg & DIRECT_RGB, buf.bg, self.palette_u32[buf.bg & np.uint32(15)])

        shape = (buf.height, buf.width, 4)
        if self._fg_work is None or self._fg_work.shape != shape:
            self._fg_work = np.empty(shape, dtype=np.uint8)
            self._bg_work = np.empty(shape, dtype=np.uint8)
        fg_cells = self._fg_work
        bg_cells = self._bg_work

        fg_cells[..., 0] = (fg24 >> 16) & 0xFF
        fg_cells[..., 1] = (fg24 >> 8) & 0xFF
        fg_cells[..., 2] = fg24 & 0xFF
        fg_cells[..., 3] = glyph & 0xFF

        bg_cells[..., 0] = (bg24 >> 16) & 0xFF
        bg_cells[..., 1] = (bg24 >> 8) & 0xFF
        bg_cells[..., 2] = bg24 & 0xFF
        bg_cells[..., 3] = (glyph >> 8) & 0x7F

        if cursor is not None and 0 <= cursor[0] < buf.width and 0 <= cursor[1] < buf.height:
            bg_cells[cursor[1], cursor[0], 3] |= 0x80
        if (
            self.fg_cells is not None
            and self.fg_cells.shape == shape
            and np.array_equal(self.fg_cells, fg_cells)
            and np.array_equal(self.bg_cells, bg_cells)
        ):
            return False
        self.fg_cells, self._fg_work = fg_cells, self.fg_cells
        self.bg_cells, self._bg_work = bg_cells, self.bg_cells
        self.cells_changed = True
        return True

    def realize(self, use_es):
        header = "#version 300 es\n" if use_es else "#version 150\n"
        fragment = FRAGMENT.replace("ATLAS_COLS", str(ATLAS_COLS))
        self.program = GL.glCreateProgram()
        for kind, source in ((GL.GL_VERTEX_SHADER, VERTEX), (GL.GL_FRAGMENT_SHADER, fragment)):
            shader = GL.glCreateShader(kind)
            GL.glShaderSource(shader, header + source)
            GL.glCompileShader(shader)
            if not GL.glGetShaderiv(shader, GL.GL_COMPILE_STATUS):
                raise RuntimeError(GL.glGetShaderInfoLog(shader).decode())
            GL.glAttachShader(self.program, shader)
        GL.glLinkProgram(self.program)
        if not GL.glGetProgramiv(self.program, GL.GL_LINK_STATUS):
            raise RuntimeError(GL.glGetProgramInfoLog(self.program).decode())
        self.vao = GL.glGenVertexArrays(1)
        self.atlas_tex, self.fg_tex, self.bg_tex = GL.glGenTextures(3)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)

        # Atlas: ATLAS_COLS glyphs per row, one byte per pixel.
        fw, fh = self.font.width, self.font.height
        n = len(self.font.glyphs)
        rows = -(-n // ATLAS_COLS)
        atlas = np.zeros((rows * ATLAS_COLS, fh, fw), dtype=np.uint8)
        atlas[:n] = self.font.glyphs * 255
        atlas = atlas.reshape(rows, ATLAS_COLS, fh, fw).transpose(0, 2, 1, 3)
        atlas = np.ascontiguousarray(atlas.reshape(rows * fh, ATLAS_COLS * fw))
        self._texture(self.atlas_tex, GL.GL_R8, GL.GL_RED, atlas)
        self._tex_shape = None
        self.cells_changed = True

    def _texture(self, tex, internal, fmt, data):
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
        h, w = data.shape[:2]
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, internal, w, h, 0, fmt, GL.GL_UNSIGNED_BYTE, data)

    def _subtexture(self, tex, fmt, data):
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        h, w = data.shape[:2]
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, 0, 0, w, h, fmt, GL.GL_UNSIGNED_BYTE, data)

    def unrealize(self):
        if self.program is not None:
            GL.glDeleteTextures([self.atlas_tex, self.fg_tex, self.bg_tex])
            GL.glDeleteVertexArrays(1, [self.vao])
            GL.glDeleteProgram(self.program)
            self.program = None
            self._tex_shape = None

    def render(self, width_px, height_px):
        GL.glViewport(0, 0, width_px, height_px)
        GL.glClearColor(0.0, 0.0, 0.0, 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        if self.fg_cells is None or self.program is None:
            return
        if self.cells_changed:
            shape = self.fg_cells.shape[:2]
            if self._tex_shape == shape:
                self._subtexture(self.fg_tex, GL.GL_RGBA, self.fg_cells)
                self._subtexture(self.bg_tex, GL.GL_RGBA, self.bg_cells)
            else:
                self._texture(self.fg_tex, GL.GL_RGBA8, GL.GL_RGBA, self.fg_cells)
                self._texture(self.bg_tex, GL.GL_RGBA8, GL.GL_RGBA, self.bg_cells)
                self._tex_shape = shape
            self.cells_changed = False
        p = self.program
        GL.glUseProgram(p)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.atlas_tex)
        GL.glUniform1i(GL.glGetUniformLocation(p, "atlas"), 0)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.fg_tex)
        GL.glUniform1i(GL.glGetUniformLocation(p, "fg_cells"), 1)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.bg_tex)
        GL.glUniform1i(GL.glGetUniformLocation(p, "bg_cells"), 2)
        GL.glUniform2i(GL.glGetUniformLocation(p, "cell_size"), self.font.width, self.font.height)
        rows, cols = self.fg_cells.shape[:2]
        GL.glUniform2i(GL.glGetUniformLocation(p, "grid"), cols, rows)
        # Place the grid like the CPU renderer does.
        top = left = 0
        if self.center:
            left = (width_px - cols * self.font.width) // 2
            top = (height_px - rows * self.font.height) // 2
        GL.glUniform2i(GL.glGetUniformLocation(p, "origin"), left, top)
        GL.glUniform1i(GL.glGetUniformLocation(p, "height_px"), height_px)
        GL.glUniform1i(GL.glGetUniformLocation(p, "cursor_rows"), self.cursor_rows)
        GL.glBindVertexArray(self.vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
