import wx
import traceback
import sys
import math
from collections import OrderedDict
from wxhelper import wx_cursor, wx_colour
PY3 = sys.version_info.major > 2
WX4 = wx.version().startswith('4')

class MusicScorePanel(wx.ScrolledWindow):
    def __init__(self, parent, renderer):
        wx.ScrolledWindow.__init__(self, parent, -1)#, style=wx.CLIP_CHILDREN )
        self.renderer = renderer
        self.draw_ops = []
        #self.SetVirtualSize(wx.Size(1450, 1001))
        self.svg = None
        self.fill_cache = {}
        self.stroke_cache = {}
        self.path_cache = {}
        self.note_paths = []
        self.current_page = renderer.empty_page
        ##self.selected_note_path_indices = set()
        ##self.selected_note_descriptions = set()
        if wx.Platform == "__WXMSW__":
            self.SetBackgroundStyle(wx.BG_STYLE_CUSTOM)
        self.buffer_width = 400
        self.buffer_height = 800
        for i in range(wx.Display.GetCount()):
            r = wx.Display(i).GetGeometry()
            self.buffer_width = max(self.buffer_width, r.GetWidth())
            self.buffer_height = max(self.buffer_height, r.GetHeight())
        self.Bind(wx.EVT_LEFT_DOWN, self.OnLeftButtonDown)
        self.Bind(wx.EVT_LEFT_UP, self.OnLeftButtonUp)
        self.Bind(wx.EVT_MOTION, self.OnMouseMotion)
        self.OnNoteSelectionChangedDesc = None
        self.cross_cursor = wx_cursor(wx.CURSOR_CROSS)
        self.pointer_cursor = wx_cursor(wx.CURSOR_ARROW)
        self.drag_start_x = None
        self.drag_start_y = None
        self.drag_rect = None
        #FAU 20250120: mouse_select_ongoing positionned to avoid the race with event of selection change in TextCtrl
        self.mouse_select_ongoing = False
        self.SetVirtualSize((self.buffer_width, self.buffer_height))
        self.SetScrollbars(20, 20, 50, 50)
        # 1.3.6.2 [JWdJ] 2015-02-14 hook events after initializing to prevent unnecessary redraws
        self.need_redraw = True
        self.redrawing = False
        # self.redraw_counter = 0
        self.Bind(wx.EVT_SIZE, self.OnSize)
        self.Bind(wx.EVT_PAINT, self.OnPaint)
        if hasattr(wx, 'EVT_DPI_CHANGED'):
            self.Bind(wx.EVT_DPI_CHANGED, self.OnDPIChanged)
        self.highlighted_notes = None
        self.highlight_follow = False
        self.previous_selection = set()
        # book view: all pages of the whole document stacked vertically, only visible pages are drawn
        self.book_pages = None
        self.book_page_tops = []
        self.book_current_index = -1
        self.book_page_bitmaps = OrderedDict()  # page index -> (cache key, bitmap)
        self.book_max_cached_pages = 8
        self.book_gap = 16
        self.book_layout_key = None
        self.book_highlight_composite = None  # (key, bitmap) of the current page with follow-score highlights

    def reset_scrolling(self):
        self.SetVirtualSize((self.buffer_width, self.buffer_height))
        self.SetScrollbars(20, 20, 50, 50)

    def get_xy_of_mouse_event(self, event):
        x, y = self.CalcUnscrolledPosition(event.GetX(), event.GetY())
        if self.is_book_mode() and 0 <= self.book_current_index < len(self.book_page_tops):
            y -= self.book_page_tops[self.book_current_index]
        return x, y

    # ---- book view -------------------------------------------------------

    def is_book_mode(self):
        return self.book_pages is not None

    def set_book_pages(self, pages, current_index=0):
        ''' show all pages stacked in one continuous scrollable view (keeps the scroll position) '''
        self.book_pages = list(pages)
        self.book_page_bitmaps.clear()
        self.book_highlight_composite = None
        self.highlighted_notes = None
        self.book_current_index = -1
        if self.book_pages:
            self.set_book_current_page(min(max(current_index, 0), len(self.book_pages) - 1))
        else:
            self.current_page = self.renderer.empty_page
        self.layout_book()
        self.Refresh()

    def clear_book(self):
        if self.book_pages is not None:
            self.book_pages = None
            self.book_page_tops = []
            self.book_current_index = -1
            self.book_page_bitmaps.clear()
            self.book_layout_key = None
            self.book_highlight_composite = None
            self.highlighted_notes = None
            self.current_page = self.renderer.empty_page
            self.reset_scrolling()
            self.Refresh()

    def book_cache_key(self):
        return (self.renderer.zoom, self.renderer.scale_factor, self.renderer.get_background_brush().GetColour().GetAsString(wx.C2S_HTML_SYNTAX))

    def layout_book(self):
        z = self.renderer.zoom
        tops = []
        y = self.book_gap
        max_width = 0
        for page in self.book_pages or []:
            tops.append(y)
            y += page.svg_height * z + self.book_gap
            max_width = max(max_width, page.svg_width * z)
        self.book_page_tops = tops
        self.book_layout_key = (z, self.renderer.scale_factor)
        self.SetVirtualSize((int(math.ceil(max_width)), int(math.ceil(y))))

    def set_book_current_page(self, index):
        ''' the current page receives mouse events and note selection; other pages lose their selection '''
        if not self.book_pages or not (0 <= index < len(self.book_pages)):
            return
        if index != self.book_current_index:
            old = self.book_current_index
            if 0 <= old < len(self.book_pages) and self.book_pages[old].selected_indices:
                self.book_pages[old].clear_note_selection()
                self.invalidate_book_page(old)
            self.book_current_index = index
            # follow-score indices belong to the previous page
            self.highlighted_notes = None
            self.book_highlight_composite = None
        self.current_page = self.book_pages[index]

    def book_page_index_at_y(self, y):
        tops = self.book_page_tops
        if not tops:
            return -1
        index = 0
        for i, top in enumerate(tops):
            if top - self.book_gap / 2.0 <= y:
                index = i
            else:
                break
        return index

    def invalidate_book_page(self, index):
        self.book_page_bitmaps.pop(index, None)

    def get_book_page_bitmap(self, index):
        ''' returns the rendered bitmap of a page; this also fills page.notes which is needed for hit testing '''
        key = self.book_cache_key()
        entry = self.book_page_bitmaps.get(index)
        if entry is not None and entry[0] == key:
            self.book_page_bitmaps.move_to_end(index)
            return entry[1]
        page = self.book_pages[index]
        z = self.renderer.zoom
        width = max(1, int(math.ceil(page.svg_width * z)) + 1)
        height = max(1, int(math.ceil(page.svg_height * z)) + 1)
        bitmap = self.renderer.create_bitmap(width, height)
        dc = wx.MemoryDC(bitmap)
        try:
            self.renderer.draw(page=page, clear_background=True, dc=dc)
        except Exception:
            print('Warning: ' + traceback.format_exc())
        finally:
            dc.SelectObject(wx.NullBitmap)
        self.book_page_bitmaps[index] = (key, bitmap)
        while len(self.book_page_bitmaps) > self.book_max_cached_pages:
            self.book_page_bitmaps.popitem(last=False)
        return bitmap

    def get_book_highlight_composite(self, index, page_bitmap):
        ''' copy of the page bitmap with the follow-score notes drawn on top. Drawing into a MemoryDC on the same
            kind of bitmap the note matrices were captured from keeps positions exact (also on HiDPI). '''
        key = (index, frozenset(self.highlighted_notes), self.highlight_follow, id(page_bitmap))
        if self.book_highlight_composite is not None and self.book_highlight_composite[0] == key:
            return self.book_highlight_composite[1]
        page = self.book_pages[index]
        width, height = self.renderer.buffer_logical_size_of(page_bitmap)
        bitmap = self.renderer.create_bitmap(width, height)
        dc = wx.MemoryDC(bitmap)
        try:
            dc.DrawBitmap(page_bitmap, 0, 0)
            indices = [i for i in self.highlighted_notes if i < len(page.note_draw_info)]
            self.renderer.draw_notes(page=page, note_indices=indices, highlight=True, dc=dc, highlight_follow=self.highlight_follow)
        except Exception:
            print('Warning: ' + traceback.format_exc())
        finally:
            dc.SelectObject(wx.NullBitmap)
        self.book_highlight_composite = (key, bitmap)
        return bitmap

    def ensure_book_page_drawn(self, index):
        if self.book_pages and 0 <= index < len(self.book_pages):
            self.get_book_page_bitmap(index)

    def activate_book_page_under_mouse(self, event):
        if not self.is_book_mode() or self.HasCapture():
            return
        x, y = self.CalcUnscrolledPosition(event.GetX(), event.GetY())
        index = self.book_page_index_at_y(y)
        if index >= 0:
            self.set_book_current_page(index)

    def paint_book(self, dc):
        dc.SetBackground(self.renderer.get_background_brush())
        dc.Clear()
        if not self.book_pages:
            return
        if self.book_layout_key != (self.renderer.zoom, self.renderer.scale_factor):
            self.layout_book()
        z = self.renderer.zoom
        vx, vy = self.CalcUnscrolledPosition(0, 0)
        cw, ch = self.GetClientSize()
        for i, top in enumerate(self.book_page_tops):
            page = self.book_pages[i]
            bottom = top + page.svg_height * z
            if bottom < vy or top > vy + ch:
                continue
            bitmap = self.get_book_page_bitmap(i)
            if i == self.book_current_index and self.highlighted_notes:
                bitmap = self.get_book_highlight_composite(i, bitmap)
            dc.DrawBitmap(bitmap, 0, int(top))
        if self.drag_rect and 0 <= self.book_current_index < len(self.book_page_tops):
            self.draw_drag_rect(dc, y_offset=self.book_page_tops[self.book_current_index])

    def scroll_to_book_page(self, index):
        if 0 <= index < len(self.book_page_tops):
            ux, uy = self.GetScrollPixelsPerUnit()
            sx, sy = self.CalcUnscrolledPosition(0, 0)
            self.Scroll(int(sx / ux) if ux else 0, int(max(0, self.book_page_tops[index] - self.book_gap) / uy) if uy else 0)

    # def get_path_under_mouse(self, event):
    #     x, y = self.get_xy_of_mouse_event(event)
    #     pt = wx.Point2D(x, y)
    #     for i, path in enumerate(self.note_paths):
    #         path_box = path.GetBox()
    #         path_box.Inset(-2.0, -2.0)
    #         if path_box.Contains(pt):
    #             self.SetCursor(self.pointer_cursor)
    #             return (i, path)
    #     return (-1, None)

    # def get_note_desc_under_mouse(self, event):
    #     x, y = self.get_xy_of_mouse_event(event)
    #     pt = wx.Point2D(x, y)
    #     for i, path in enumerate(self.note_paths):
    #         path_box = path.GetBox()
    #         path_box.Inset(-2.0, -2.0)
    #         if path_box.Contains(pt):
    #             self.SetCursor(self.pointer_cursor)
    #             return (i, path)
    #     return (-1, None)

    # def move_selection(self, direction):
    #     if not self.renderer.notes or not self.renderer.selected_indices:
    #         return
    #     index = min(self.renderer.selected_indices) + direction
    #     if index < 0:
    #         index = 0
    #     elif index >= len(self.renderer.notes):
    #         index = len(self.renderer.notes)-1
    #     self.renderer.clear_note_selection()
    #     self.renderer.add_note_to_selection(index)
    #     self.redraw()
    #     if self.OnNoteSelectionChangedDesc:
    #         self.OnNoteSelectionChangedDesc(self.renderer.selected_indices)

    def OnLeftButtonDown(self, event):
        if event.LeftDown():
            #FAU 20250126: mouse_select_ongoing positionned to avoid the race with event of selection change in TextCtrl
            self.mouse_select_ongoing = True
            self.SetFocus()
            self.activate_book_page_under_mouse(event)
            page = self.current_page
            old_selection = page.selected_indices.copy()
            self.previous_selection = old_selection
            page.clear_note_selection()
            x, y = self.get_xy_of_mouse_event(event)
            note_index = page.hit_test(x, y)
            if note_index is None:
                close_note_index = page.hit_test(x, y, return_closest_hit=True)
            else:
                close_note_index = None

            if note_index is not None:
                page.add_note_to_selection(note_index)
            else:
                self.drag_start_x, self.drag_start_y = self.get_xy_of_mouse_event(event)
                self.CaptureMouse()
                self.OnMouseMotion(event)

            if old_selection != page.selected_indices:
                self.redraw()
            #if old_selection != self.renderer.selected_indices or note_index is not None:
            self.OnNoteSelectionChangedDesc(page.selected_indices, close_note_index=close_note_index, is_click=True)

    def OnLeftButtonUp(self, event):
        if self.HasCapture():
            try:
                self.ReleaseMouse()
            except:
                pass
            self.drag_start_x = None
            self.drag_start_y = None
            self.drag_rect = None
            self.OnMouseMotion(event)
            self.redraw()
        #FAU 20250126: mouse_select_ongoing positionned to avoid the race with event of selection change in TextCtrl
        self.mouse_select_ongoing = False

    def OnMouseMotion(self, event):
        page = self.current_page
        if self.HasCapture():
            if self.drag_start_x is not None and self.drag_start_y is not None:
                add_selection = event.ControlDown() or event.CmdDown()
                x, y = self.get_xy_of_mouse_event(event)
                self.drag_rect = (min(self.drag_start_x, x), min(self.drag_start_y, y), abs(self.drag_start_x-x), abs(self.drag_start_y-y))
                rect = wx.Rect(*map(int, self.drag_rect))
                old_selection = page.selected_indices.copy()
                page.select_notes(rect)
                if old_selection != page.selected_indices and self.OnNoteSelectionChangedDesc:
                    if add_selection:
                        page.selected_indices = self.previous_selection.union(page.selected_indices)
                    active_note_index = page.hit_test(x, y, return_closest_hit=True)
                    self.OnNoteSelectionChangedDesc(page.selected_indices, active_note_index=active_note_index)
                self.redraw()
        else:
            x, y = self.get_xy_of_mouse_event(event)
            if self.is_book_mode() and self.book_pages:
                # hovering only changes the cursor shape, it must not change the active page
                x, y = self.CalcUnscrolledPosition(event.GetX(), event.GetY())
                index = self.book_page_index_at_y(y)
                page = self.book_pages[index]
                y -= self.book_page_tops[index]
            if page.hit_test(x, y) is not None:
                self.SetCursor(self.pointer_cursor)
            else:
                self.SetCursor(self.cross_cursor)
            #FAU 20250126: mouse_select_ongoing positionned to avoid the race with event of selection change in TextCtrl
            self.mouse_select_ongoing = False

    def update_scale_factor(self):
        # render at the display's native resolution (e.g. 2x on Retina) to avoid blurry music
        if wx.Platform == "__WXMAC__" and hasattr(self, 'GetContentScaleFactor'):
            return self.renderer.set_scale_factor(self.GetContentScaleFactor())
        return False

    def OnDPIChanged(self, evt):
        if self.is_book_mode():
            self.update_scale_factor()
            self.Refresh()
        elif self.update_scale_factor() and self.current_page != self.renderer.empty_page:
            self.redraw()
        evt.Skip()

    def OnSize(self, evt):
        if self.is_book_mode():
            self.update_scale_factor()
            self.Refresh()
            evt.Skip()
            return
        if self.update_scale_factor() and self.current_page != self.renderer.empty_page:
            self.renderer.update_buffer(self.current_page)
            self.need_redraw = True
        w, h = self.GetClientSize()
        # 1.3.6.2 [JWdJ] 2015-02-14 prevent unneeded redraws
        if w != self.renderer.min_width or h != self.renderer.min_height:
            self.renderer.min_width = w
            self.renderer.min_height = h
            if self.current_page != self.renderer.empty_page:
                self.renderer.update_buffer(self.current_page)
                self.redraw()

    def OnPaint(self, evt):
        # The buffer already contains our drawing, so no need to
        # do anything else but create the buffered DC.  When this
        # method exits and dc is collected then the buffer will be
        # blitted to the paint DC automagically
        ##if wx.Platform == "__WXMSW__":
        ##    dc = wx.BufferedPaintDC(self, self.renderer.buffer, wx.BUFFER_VIRTUAL_AREA)
        ##else:
        dc = wx.PaintDC(self)
        self.PrepareDC(dc)
        if self.is_book_mode():
            self.paint_book(dc)
            return
        if self.current_page != self.renderer.empty_page:
            if self.need_redraw:
                self.Draw()
                self.need_redraw = False
            dc.DrawBitmap(self.renderer.buffer, 0, 0)
            if self.highlighted_notes:
                self.renderer.draw_notes(page=self.current_page, note_indices=self.highlighted_notes, highlight=True, dc=dc, highlight_follow=self.highlight_follow)
        else:
            #dc.SetBackground(wx.WHITE_BRUSH)
            dc.SetBackground(self.renderer.get_background_brush())
            dc.Clear()

    def set_page(self, page):
        self.clear_book()
        is_other_page = self.current_page and page and self.current_page.index != page.index
        self.current_page = page
        self.redraw()
        if is_other_page:
            self.Scroll(0, 0)

    def clear(self):
        if self.is_book_mode():
            self.book_pages = []
            self.book_page_tops = []
            self.book_page_bitmaps.clear()
            self.book_current_index = -1
        self.current_page = self.renderer.empty_page
        self.renderer.clear()
        self.Refresh()

    def redraw(self):
        if self.redrawing:
            return

        if self.is_book_mode():
            # zoom/scale changes trigger a new layout in paint_book; otherwise only the current page changed (selection)
            if self.book_layout_key == (self.renderer.zoom, self.renderer.scale_factor):
                self.invalidate_book_page(self.book_current_index)
            else:
                self.book_page_bitmaps.clear()
                self.layout_book()
            self.Refresh()
            self.Update()
            return

        page = self.current_page
        if page is None:
            return

        z = self.renderer.zoom
        w, h = int(page.svg_width * z), int(page.svg_height * z)
        self.redrawing = True
        try:
            self.SetVirtualSize((w, h)) # triggers redraw again
            self.note_paths = []
            self.need_redraw = True
            self.update_scale_factor()
            self.renderer.update_buffer(page)
            # self.redraw_counter += 1
            # print 'need_redraw %d' % self.redraw_counter
            self.Refresh()
            self.Update()
        finally:
            self.redrawing = False

    def draw_drag_rect(self, dc, y_offset=0):
        if self.drag_rect:
            dc = wx.GraphicsContext.Create(dc)
            #z = self.renderer.zoom
            #dc.Scale(z, z)
            x, y, width, height = self.drag_rect
            y += y_offset
            #FAU Width argument for pen is an int not a float.
            #dc.SetPen( dc.CreatePen(wx.Pen(wx_colour('black'), 1.0, style=wx.DOT )) )
            dc.SetPen( dc.CreatePen(wx.Pen(wx_colour('black'), width=1, style=wx.DOT )) )
            dc.SetBrush(dc.CreateBrush(wx.Brush(wx_colour('#fffbc6'), wx.SOLID)))
            path = dc.CreatePath()
            path.MoveToPoint(x, y)
            path.AddLineToPoint(x+width, y)
            path.AddLineToPoint(x+width, y+height)
            path.AddLineToPoint(x, y+height)
            path.AddLineToPoint(x, y)
            dc.DrawPath(path)

    def draw_notes_highlighted(self, note_indices, highlight_follow=False):
        if self.is_book_mode():
            # kept until cleared with None; paint_book draws them on top of the current page
            new_notes = set(note_indices) if note_indices else None
            if new_notes != self.highlighted_notes or highlight_follow != self.highlight_follow:
                self.highlighted_notes = new_notes
                self.highlight_follow = highlight_follow
                self.Refresh()
                self.Update()
            return
        self.highlighted_notes = note_indices
        self.redrawing = True
        self.highlight_follow = highlight_follow
        try:
            self.Refresh()
            self.Update()
        finally:
            self.redrawing = False
            if not wx.Platform == "__WXMAC__":
                self.highlighted_notes = None

    def Draw(self):
        dc = wx.BufferedDC(None, self.renderer.buffer)
        if not WX4:
            dc.BeginDrawing()
        try:
            #dc.SetBackground(wx.WHITE_BRUSH)
            dc.SetBackground(self.renderer.get_background_brush())
            dc.Clear()
            self.draw_drag_rect(dc)
            if self.current_page != self.renderer.empty_page:
                self.renderer.draw(page=self.current_page, clear_background=False, dc=dc)
        except Exception as e:
            error_msg = traceback.format_exc()
            print('Warning: ' + error_msg)
        finally:
            if not WX4:
                dc.EndDrawing()



