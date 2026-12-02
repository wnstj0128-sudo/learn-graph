from __future__ import annotations

import logging
import math
import os
from html import escape
from pathlib import Path

import networkx as nx
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPen, QTextDocument
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QFileDialog, QGraphicsItem, QGraphicsScene, QGraphicsView, QSplitter, QVBoxLayout, QWidget,
)
from urllib.error import HTTPError, URLError

from .knowledge import (
    KINDS, RELATIONS, extract_relationships, llm_answer, node_key, put_edge, put_node,
    rebuild_graph, records_for, save_relationships, search,
)
from .records import show_record
from .schedule import space_options
from .ui import ESPRESSO, MOCHA, ORANGE, Page, button, card, clear, combo, edit_form, label, line, row, rule, scroll, yes

NODE_COLORS = {
    "course": MOCHA, "project": ESPRESSO, "concept": "#EDCBAA",
    "note": "#F2DFC9", "chat": "#F5F5DC", "problem": "#F3C2B7", "solution": "#E6CEBB",
}


def open_node(app, node):
    kind = node["kind"]
    if kind in ("course", "project"):
        app.go("spaces", space_id=node["space_id"])
    elif kind in ("note", "chat"):
        show_record(app, kind, node["record_id"])


def graph_positions(nodes, edges):
    graph = nx.Graph()
    graph.add_nodes_from(nodes)
    graph.add_edges_from((e["src"], e["dst"]) for e in edges)
    positions = {}
    x_offset = 0
    for component in sorted(nx.connected_components(graph), key=lambda block: (-len(block), min(block))):
        root = min(component, key=lambda key: (not key.startswith("space:"), -graph.degree(key), key))
        rings = list(nx.bfs_layers(graph, root))
        stride = 167
        radii = [0] + [max(stride * depth, len(ring) * 115 / math.tau)
                       for depth, ring in enumerate(rings[1:], 1)]
        for radius, ring in zip(radii, rings):
            center = x_offset + max(radii) + 80
            for index, key in enumerate(sorted(ring)):
                angle = math.tau * index / len(ring) - math.pi / 2
                positions[key] = (center + radius * math.cos(angle), radius * math.sin(angle))
        x_offset += 2 * max(radii) + 175
    return positions


class GraphView(QGraphicsView):
    def __init__(self, selected):
        super().__init__()
        self.selected = selected
        self.canvas = QGraphicsScene(self)
        self.setScene(self.canvas)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#FBF8F3"))
        self.setMinimumHeight(425)
        self.setAccessibleName("지식 그래프")
        self.canvas.selectionChanged.connect(self.selection)
        self.boxes = {}
        self.zoom_factor = 1.0
        self.pending_fit = True

    def draw(self, nodes, edges):
        self.canvas.blockSignals(True)
        self.canvas.clear()
        self.boxes = {}
        positions = graph_positions(nodes, edges)
        for edge in edges:
            x1, y1 = positions[edge["src"]]
            x2, y2 = positions[edge["dst"]]
            manual = edge["origin"] == "직접"
            color = ORANGE if manual else ("#925225" if edge["origin"] == "AI" else "#BDAB99")
            pen = QPen(QColor(color), 2 if manual else 1)
            if edge["origin"] == "자동":
                pen.setStyle(Qt.PenStyle.DashLine)
            elif edge["origin"] == "AI":
                pen.setStyle(Qt.PenStyle.DashDotLine)
            relation = self.canvas.addLine(x1, y1, x2, y2, pen)
            relation.setToolTip(f"{edge['relation']} · {edge['origin']}")
        for key, node in nodes.items():
            x, y = positions[key]
            kind = node["kind"]
            dark = kind in ("course", "project")
            rect = self.canvas.addRect(x - 58, y - 23, 116, 46, QPen(QColor("#A88669")),
                                       QColor(NODE_COLORS.get(kind, "#F3E7DA")))
            rect.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
            rect.setData(0, key)
            rect.setToolTip(f"{KINDS.get(kind, kind)} · {node['label']}")
            title = node["label"]
            if len(title) > 12:
                title = title[:11] + "…"
            text = self.canvas.addSimpleText(title)
            text.setBrush(QColor("white" if dark else "#4A2D1E"))
            text.setParentItem(rect)
            text.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            bounds = text.boundingRect()
            if bounds.width() > 104:
                text.setScale(104 / bounds.width())
            text.setPos(x - bounds.width() * text.scale() / 2, y - bounds.height() * text.scale() / 2)
            self.boxes[key] = rect
        if not nodes:
            text = self.canvas.addSimpleText("표시할 노드가 없습니다.")
            text.setBrush(QColor(MOCHA))
        self.canvas.setSceneRect(self.canvas.itemsBoundingRect().adjusted(-30, -35, 30, 35))
        self.canvas.blockSignals(False)
        self.pending_fit = True

    def showEvent(self, event):
        super().showEvent(event)
        if self.pending_fit:
            self.pending_fit = False
            self.fit()
            selected = self.canvas.selectedItems()
            if selected:
                self.focus_node(selected[0].data(0))

    def fit(self):
        self.resetTransform()
        self.fitInView(self.canvas.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        factor = self.transform().m11()
        if factor > 1.25:
            self.scale(1.25 / factor, 1.25 / factor)
        self.zoom_factor = self.transform().m11()

    def zoom(self, factor):
        if max(0.025, self.zoom_factor / 8) <= self.zoom_factor * factor <= 8:
            self.scale(factor, factor)
            self.zoom_factor *= factor

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.zoom(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)
            event.accept()
        else:
            super().wheelEvent(event)

    def selection(self):
        items = self.canvas.selectedItems()
        if items:
            self.selected(items[0].data(0))

    def focus_node(self, key):
        rect = self.boxes.get(key)
        if rect:
            self.canvas.clearSelection()
            rect.setSelected(True)
            if self.zoom_factor < 0.6:
                self.zoom(0.8 / self.zoom_factor)
            self.centerOn(rect)


class GraphPage(Page):
    def __init__(self, app, scope=None, selected=None):
        self.selected_key = selected
        super().__init__(app, "지식 그래프", "노드를 선택해 메모와 대화에서 관계의 근거를 확인합니다.",
                         (button("＋ 노드", self.add_node), button("그래프 새로 만들기", self.rebuild, "primary")))
        rebuild_graph(self.store)
        self.picker = combo([("모든 과목 / 프로젝트", None)] + space_options(self.store), scope)
        self.picker.currentIndexChanged.connect(lambda _: app.go("graph", scope=self.picker.currentData()))
        self.nodes = {n["id"]: n for n in self.store.rows(
            "SELECT * FROM graph_nodes WHERE (? IS NULL OR space_id=?) ORDER BY kind,label", scope, scope,
        )}
        self.edges = [e for e in self.store.rows("SELECT * FROM graph_edges") if e["src"] in self.nodes and e["dst"] in self.nodes]
        self.query = line(placeholder="노드 이름 검색")
        self.matches = combo([("검색 결과", None)])
        self.query.textChanged.connect(self.update_matches)
        self.query.returnPressed.connect(self.first_match)
        self.matches.activated.connect(lambda _index: self.view.focus_node(self.matches.currentData()))
        self.view = GraphView(self.inspect)
        self.view.draw(self.nodes, self.edges)
        self.layout.addLayout(row(self.picker, self.query, self.matches))
        self.endpoint = self.store.setting("llm_endpoint")
        self.model = self.store.setting("llm_model")
        self.extract_button = button("AI 관계 추출", self.analyze)
        self.analysis_status = label("", "muted", True)
        if self.endpoint and self.model:
            self.layout.addLayout(row(self.analysis_status, None, self.extract_button))
        zoom_out = button("−", lambda: self.view.zoom(1 / 1.2))
        zoom_out.setAccessibleName("그래프 축소")
        zoom_in = button("＋", lambda: self.view.zoom(1.2))
        zoom_in.setAccessibleName("그래프 확대")
        legend = "점선 자동  ·  일점쇄선 AI  ·  주황색 실선 직접" if self.endpoint and self.model else "점선 자동  ·  주황색 실선 직접"
        self.layout.addLayout(row(label(legend, "muted", True), None,
                                  button("＋ 관계", self.add_edge), zoom_out, zoom_in, button("맞춤", self.view.fit)))
        split = QSplitter()
        split.addWidget(self.view)
        panel, self.details = card(margins=(12, 12, 12, 12))
        inspect_area = scroll(panel)
        inspect_area.setMinimumWidth(210)
        split.addWidget(inspect_area)
        split.setChildrenCollapsible(False)
        split.setSizes([630, 270])
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        self.layout.addWidget(split)
        self.details.addWidget(label("노드를 선택하세요.", "muted", True))
        self.details.addStretch()
        if selected in self.nodes:
            self.view.focus_node(selected)
        self.finish()

    def rebuild(self):
        self.app.refresh()

    def update_matches(self):
        self.matches.clear()
        self.matches.addItem("검색 결과", None)
        query = self.query.text().strip().casefold()
        if query:
            for key, node in self.nodes.items():
                if query in node["label"].casefold():
                    self.matches.addItem(node["label"], key)

    def first_match(self):
        if self.matches.count() > 1:
            self.matches.setCurrentIndex(1)
            self.view.focus_node(self.matches.currentData())

    def inspect(self, key):
        node = self.nodes.get(key)
        if not node:
            return
        self.selected_key = key
        self.app.params["selected"] = key
        clear(self.details)
        self.details.addWidget(label(KINDS.get(node["kind"], node["kind"]), "badge"))
        self.details.addWidget(label(node["label"], "section", True))
        if node["kind"] in ("course", "project", "note", "chat"):
            self.details.addWidget(button("원본 기록 열기" if node["kind"] in ("note", "chat") else "상세 페이지 열기",
                                          lambda: open_node(self.app, node), "primary"))
        if key.startswith("manual:"):
            self.details.addWidget(button("직접 추가한 노드 삭제", lambda: self.remove_node(key), "danger"))
        displayed = set()
        for edge in self.edges:
            if key not in (edge["src"], edge["dst"]):
                continue
            endpoint = edge["dst"] if edge["src"] == key else edge["src"]
            if endpoint not in self.nodes:
                continue
            name = self.nodes[endpoint]["label"]
            self.details.addWidget(rule())
            relation = f"{edge['relation']} · {edge['origin']}"
            self.details.addWidget(label(relation, "caption"))
            self.details.addWidget(button(name, lambda value=endpoint: self.view.focus_node(value), "quiet"))
            source = self.nodes.get(edge["source_id"])
            if source and source["kind"] in ("note", "chat") and source["id"] not in displayed:
                displayed.add(source["id"])
                self.details.addWidget(button(f"근거 열기 · {source['label']}",
                                              lambda v=source: open_node(self.app, v), "quiet"))
            if edge["evidence"]:
                self.details.addWidget(label(edge["evidence"], "muted", True))
            if edge["origin"] in ("직접", "AI"):
                self.details.addWidget(button("이 관계 삭제", lambda v=edge: self.remove_edge(v), "danger"))
        self.details.addStretch()

    def add_node(self):
        options = space_options(self.store)
        if not options:
            self.app.info("과목 또는 프로젝트를 먼저 추가하세요.")
            return
        fields = {
            "space": ("과목 / 프로젝트", combo(options, self.picker.currentData())),
            "kind": ("종류", combo([(KINDS[key], key) for key in ("concept", "problem", "solution")])),
            "title": ("이름", line()),
        }

        def save(values):
            title = values["title"].strip()
            if not title:
                raise ValueError("노드 이름을 입력하세요.")
            key = "manual:" + node_key(values["space"], values["kind"], title)
            with self.store.db:
                put_node(self.store.db, key, values["space"], values["kind"], title)
            return values["space"], key

        accepted, result = edit_form(self.app, "그래프 노드 추가", fields, save)
        if accepted:
            self.app.go("graph", scope=result[0], selected=result[1])

    def add_edge(self):
        if len(self.nodes) < 2:
            self.app.info("관계를 추가하려면 노드가 두 개 이상 필요합니다.")
            return
        options = [(f"{node['label']} · {KINDS.get(node['kind'], node['kind'])}", key) for key, node in self.nodes.items()]
        sources = [entry for entry in options if self.nodes[entry[1]]["kind"] in ("note", "chat")]
        fields = {
            "start": ("출발 노드", combo(options, self.selected_key)),
            "end": ("연결 노드", combo(options, options[1][1])),
            "relationship": ("관계", combo([(entry, entry) for entry in RELATIONS])),
            "source": ("출처 (선택)", combo([("출처 없음", "")] + sources)),
        }

        def save(values):
            if values["start"] == values["end"]:
                raise ValueError("서로 다른 두 노드를 선택하세요.")
            with self.store.db:
                put_edge(self.store.db, values["start"], values["end"], values["relationship"], "직접", values["source"])

        accepted, _ = edit_form(self.app, "직접 관계 추가", fields, save)
        if accepted:
            self.app.refresh()

    def remove_edge(self, edge):
        if yes(self.app, "관계 삭제", f"선택한 ‘{edge['origin']}’ 관계를 삭제합니다."):
            self.app.mutate(lambda: self.store.delete("graph_edges", edge["id"]))

    def remove_node(self, key):
        if yes(self.app, "노드 삭제", "직접 추가한 노드와 이 노드에 연결된 관계를 삭제합니다."):
            self.app.mutate(lambda: self.store.delete("graph_nodes", key))

    def analyze(self):
        records = {record["node"]: record for record in records_for(self.store, self.picker.currentData()) if record["body"].strip()}
        if not records:
            self.app.info("분석할 학습 메모 또는 대화 기록을 먼저 저장하세요.")
            return
        options = [(f"{v['space']} · {v['title']} ({KINDS[v['kind']]})", k) for k, v in records.items()]
        source = combo(options, self.selected_key)
        fields = {"source": ("분석할 기록", source)}
        accepted, record = edit_form(
            self.app, "AI 관계 추출", fields, lambda values: records[values["source"]],
            "계속하면 선택한 기록의 본문 앞 6,000자가 설정한 API로 전송됩니다. 원본 구절을 인용한 관계만 그래프에 저장합니다.",
            confirm="분석 요청",
        )
        if not accepted:
            return
        self.extract_button.setEnabled(False)
        self.analysis_status.setText("관계를 분석하는 중…")
        key = self.app.api_key or os.environ.get("LEARNGRAPH_API_KEY", "")
        job = ApiJob(extract_relationships, self.endpoint, self.model, key, record["body"][:6000])

        def result(value, ok):
            self.extract_button.setEnabled(True)
            if not ok:
                self.analysis_status.setText(value)
            elif not value:
                self.analysis_status.setText("원본에서 확인할 수 있는 관계를 찾지 못했습니다.")
            else:
                amount = self.app.safe(lambda: save_relationships(self.store, record, value), self.analysis_status.setText)
                if amount:
                    self.app.go("graph", scope=record["space_id"], selected=record["node"])

        start_api(job, self, result)


class ApiSignals(QObject):
    ready = Signal(object, bool)


class ApiJob(QRunnable):
    def __init__(self, task, *args):
        super().__init__()
        self.task, self.args = task, args
        self.signals = ApiSignals()

    def run(self):
        try:
            result = self.task(*self.args)
        except HTTPError as error:
            self.signals.ready.emit(f"API 요청 실패 (HTTP {error.code}). 연결 설정을 확인하세요.", False)
        except (OSError, URLError, ValueError, KeyError, TypeError, IndexError) as error:
            logging.warning("AI request failed: %s", type(error).__name__)
            self.signals.ready.emit(str(error) if isinstance(error, ValueError) else "API 연결 또는 응답 처리에 실패했습니다.", False)
        else:
            self.signals.ready.emit(result, True)


class SearchPage(Page):
    def __init__(self, app):
        super().__init__(app, "AI 학습 검색", "질문에서 핵심 단어를 찾아 저장한 학습 기록과 그래프를 검색합니다.")
        panel = self.section("학습 기록 검색")
        self.question = line(placeholder="예: 내가 ArcFace를 공부하면서 어떤 오류를 겪었지?")
        self.question.returnPressed.connect(self.run)
        panel.addLayout(row(self.question, button("검색", self.run, "primary")))
        self.endpoint = self.store.setting("llm_endpoint")
        if self.endpoint and self.store.setting("llm_model"):
            panel.addWidget(label("AI 답변을 요청하면 질문과 아래에 표시된 출처 발췌문이 설정한 API로 전송됩니다.", "muted", True))
        else:
            panel.addLayout(row(label("로컬 검색 사용 중", "muted"), None, button("AI 설정", lambda: app.go("settings"), "quiet")))
        body = QWidget()
        body.setObjectName("workspace")
        self.results_layout = QVBoxLayout(body)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(11)
        self.layout.addWidget(body)
        self.finish()

    def run(self):
        query = self.question.text().strip()
        if not query:
            return
        self.app.safe(lambda: self.show_results(query))

    def show_results(self, query):
        rebuild_graph(self.store)
        results, related = search(self.store, query)
        clear(self.results_layout)
        if related:
            panel, content = card()
            content.addWidget(label("관련 그래프 노드", "section"))
            for node in related[:6]:
                content.addWidget(button(f"{node['label']} · {KINDS.get(node['kind'], node['kind'])}",
                                         lambda v=node: self.app.go("graph", scope=v["space_id"], selected=v["id"]), "quiet"))
            self.results_layout.addWidget(panel)
        if not results:
            panel, content = card()
            content.addWidget(label("질문과 일치하는 원본 학습 기록을 찾지 못했습니다.", "muted", True))
            self.results_layout.addWidget(panel)
            return
        model = self.store.setting("llm_model")
        if self.endpoint and model:
            panel, content = card("soft")
            answer = label("아래 기록을 바탕으로 답변을 요청할 수 있습니다.", "muted", True)
            answer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            trigger = button("AI 답변 요청", role="accent")
            content.addLayout(row(label("AI 답변", "section"), None, trigger))
            content.addWidget(answer)
            trigger.clicked.connect(lambda: self.ask(trigger, answer, model, query, results))
            self.results_layout.addWidget(panel)
        for index, record in enumerate(results, 1):
            panel, content = card()
            content.addLayout(row(label(f"[{index}] {record['title']}", "section", True), None,
                                  button("원본 열기", lambda v=record: show_record(
                                      self.app, v["kind"], v["id"]), "quiet")))
            content.addWidget(label(f"{record['space']}  ·  {KINDS[record['kind']]}  ·  {record['created'][:10]}", "muted"))
            if record["excerpt"]:
                content.addWidget(label(record["excerpt"], wrap=True))
            self.results_layout.addWidget(panel)

    def ask(self, trigger, answer, model, query, records):
        trigger.setEnabled(False)
        answer.setText("답변을 요청하는 중…")
        job = ApiJob(llm_answer, self.endpoint, model, self.app.api_key or os.environ.get("LEARNGRAPH_API_KEY", ""),
                     query, records)

        def result(message, _success):
            answer.setText(message)
            trigger.setEnabled(True)

        start_api(job, trigger, result)


class ApiReceiver(QObject):
    def __init__(self, owner, callback):
        super().__init__(owner)
        self.callback = callback

    @Slot(object, bool)
    def deliver(self, message, success):
        self.callback(message, success)
        self.deleteLater()


def start_api(job, owner, callback):
    receiver = ApiReceiver(owner, callback)
    job.signals.ready.connect(receiver.deliver, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(job)


def portfolio_html(space, records, nodes, edges, materials):
    def table_rows(values):
        return "".join(f"<li>{escape(value)}</li>" for value in values)

    def group(title, values):
        return f"<h2>{escape(title)}</h2><ul>{table_rows(values)}</ul>" if values else ""

    name = escape(space["name"])
    body = [f"<h1>{name}</h1><p>LearnGraph · 학습 포트폴리오</p>"]
    if space["description"]:
        body.append(f"<p>{escape(space['description']).replace(chr(10), '<br>')}</p>")
    body.append(group("기록에서 추출한 학습 개념", sorted({n["label"] for n in nodes.values() if n["kind"] == "concept"})))
    chronological = sorted(records, key=lambda v: v["created"])
    body.append(group("학습 기록 타임라인", [
        f"{row['created'][:10]} · {row['title']} ({KINDS[row['kind']]})" for row in chronological
    ]))
    body.append(group("관련 자료", [row["title"] for row in materials]))
    body.append(group("관련 지식 그래프", [
        f"{nodes[e['src']]['label']} — {e['relation']} — {nodes[e['dst']]['label']} ({e['origin']})"
        + (f" · 출처 {nodes[e['source_id']]['label']}" if e["source_id"] in nodes else "")
        for e in edges
    ]))
    for record in chronological:
        content = escape(record["body"][:1200]).replace(chr(10), "<br>")
        body.append(f"<h3>{escape(record['title'])}</h3><p>{content}</p>")
    if not records and not nodes and not materials:
        body.append("<p>저장된 학습 기록이 없습니다.</p>")
    return ("<!doctype html><html lang='ko'><head><meta charset='UTF-8'>"
            f"<title>{name} · LearnGraph</title>"
            "<style>body{color:#35271f;font-family:'Malgun Gothic',sans-serif;max-width:55em;margin:2em auto;padding:1em;"
            "line-height:1.5}h1,h2{color:#6f4e37}h2{margin-top:1.6em}</style></head><body>"
            + "".join(body) + "</body></html>")


class Portfolio(Page):
    def __init__(self, app, scope=None):
        super().__init__(app, "학습 포트폴리오", "저장한 학습 기록을 과목 또는 프로젝트별로 정리합니다.")
        options = space_options(self.store)
        if not options:
            self.section("학습 기록").addWidget(label("포트폴리오를 만들 과목 또는 프로젝트를 먼저 추가하세요.", "muted"))
            self.finish()
            return
        picker = combo(options, scope)
        key = picker.currentData()
        picker.currentIndexChanged.connect(lambda _: app.go("portfolio", scope=picker.currentData()))
        controls = self.section("과목 / 프로젝트 선택")
        controls.addLayout(row(picker, None,
                               button("HTML 저장", lambda: self.export(False)),
                               button("PDF 저장", lambda: self.export(True), "primary")))
        rebuild_graph(self.store)
        self.space = self.store.get("spaces", key)
        records = records_for(self.store, key)
        nodes = {n["id"]: n for n in self.store.rows("SELECT * FROM graph_nodes WHERE space_id=?", key)
                 if n["kind"] not in ("course", "project") or records}
        edges = [e for e in self.store.rows("SELECT * FROM graph_edges") if e["src"] in nodes and e["dst"] in nodes]
        materials = self.store.rows("SELECT * FROM materials WHERE space_id=?", key)
        self.html = portfolio_html(self.space, records, nodes, edges, materials)
        content = self.section(self.space["name"])
        if self.space["description"]:
            content.addWidget(label(self.space["description"], wrap=True))
        content.addLayout(row(label(f"메모 {sum(v['kind'] == 'note' for v in records)}개", "badge"),
                              label(f"대화 {sum(v['kind'] == 'chat' for v in records)}개", "badge"),
                              label(f"자료 {len(materials)}개", "badge"), None,
                              button("그래프 열기", lambda: app.go("graph", scope=key), "quiet")))
        concepts_section = self.section("기록에서 추출한 학습 개념")
        names = sorted({n["label"] for n in nodes.values() if n["kind"] == "concept"})
        concepts_section.addWidget(label("  ·  ".join(names) if names else "추출된 개념이 없습니다.", "muted", True))
        timeline = self.section("학습 기록 타임라인")
        if not records:
            timeline.addWidget(label("저장된 메모 또는 대화가 없습니다.", "muted"))
        for record in sorted(records, key=lambda v: v["created"]):
            timeline.addLayout(row(label(record["created"][:10], "caption"),
                                   label(record["title"], wrap=True), None,
                                   button("기록 열기", lambda v=record: show_record(
                                       app, v["kind"], v["id"]), "quiet")))
        self.finish()

    def export(self, pdf):
        extension = ".pdf" if pdf else ".html"
        path, _ = QFileDialog.getSaveFileName(self, "포트폴리오 내보내기", "LearnGraph" + extension,
                                             f"{extension[1:].upper()} (*{extension})")
        if not path:
            return
        if not path.lower().endswith(extension):
            path += extension
        if self.app.safe(lambda: (self.save_export(Path(path), pdf), True)[1]):
            self.app.info("포트폴리오를 저장했습니다.")

    def save_export(self, destination, pdf):
        if not pdf:
            destination.write_text(self.html, encoding="utf-8")
            return
        scratch = destination.with_name(destination.name + ".tmp")
        if scratch.exists():
            raise ValueError("내보내기 임시 파일이 이미 있습니다.")
        try:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(scratch))
            document = QTextDocument()
            document.setHtml(self.html)
            document.print_(printer)
            if not scratch.exists() or scratch.stat().st_size < 100:
                raise OSError("PDF 파일을 만들 수 없습니다.")
            scratch.replace(destination)
        finally:
            scratch.unlink(missing_ok=True)

