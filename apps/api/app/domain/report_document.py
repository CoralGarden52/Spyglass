"""Bounded, allowlisted editor JSON; raw HTML and arbitrary CSS never persist."""

import json
import re
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

NODE_TYPES = {
    "doc",
    "paragraph",
    "heading",
    "text",
    "hardBreak",
    "bulletList",
    "orderedList",
    "listItem",
    "taskList",
    "taskItem",
    "blockquote",
    "codeBlock",
    "horizontalRule",
    "table",
    "tableRow",
    "tableHeader",
    "tableCell",
}
BLOCKS = {
    "paragraph",
    "heading",
    "bulletList",
    "orderedList",
    "taskList",
    "blockquote",
    "codeBlock",
    "horizontalRule",
    "table",
}
FONTS = {"Arial", "Georgia", "monospace", "SimSun", "Microsoft YaHei"}
COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")


def validate_table(rows: list["DocumentNode"]) -> None:
    occupied: set[tuple[int, int]] = set()
    widths = []
    for r, row in enumerate(rows):
        c = 0
        for cell in row.content or []:
            while (r, c) in occupied:
                c += 1
            attrs = cell.attrs or {}
            colspan, rowspan = attrs.get("colspan", 1), attrs.get("rowspan", 1)
            if c + colspan > 20 or r + rowspan > len(rows):
                raise ValueError("表格最多 20 列，合并单元格不能超出表格")
            for row_index in range(r, r + rowspan):
                for column in range(c, c + colspan):
                    if (row_index, column) in occupied:
                        raise ValueError("表格合并单元格重叠")
                    occupied.add((row_index, column))
            c += colspan
        widths.append(
            max((column + 1 for row_index, column in occupied if row_index == r), default=0)
        )
    if not widths or not widths[0] or len(set(widths)) != 1 or len(rows) > 1000:
        raise ValueError("表格各行列数必须相同且最多 1000 行")


def valid_link(value: str) -> bool:
    if any(ord(char) < 32 for char in value) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError:
        return False
    return (
        (
            parsed.scheme in {"http", "https"}
            and bool(hostname)
            and not parsed.username
            and not parsed.password
        )
        or (parsed.scheme == "mailto" and bool(parsed.path))
        or bool(re.fullmatch(r"#(?:evidence|report-section)-[\w-]+", value))
    )


class DocumentMark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["bold", "italic", "underline", "strike", "code", "highlight", "textStyle", "link"]
    attrs: dict[str, Any] | None = None

    @model_validator(mode="after")
    def safe_attributes(self) -> Self:
        attrs = self.attrs or {}
        allowed = {
            "highlight": {"color"},
            "textStyle": {"color", "fontSize", "fontFamily"},
            "link": {"href", "target", "rel", "class", "title"},
        }.get(self.type, set())
        if attrs.keys() - allowed:
            raise ValueError("不支持的文字样式")
        for key, value in attrs.items():
            if value is None:
                continue
            if not isinstance(value, str):
                raise ValueError("文字样式必须为字符串")
            if key == "color" and not COLOR.fullmatch(value):
                raise ValueError("颜色必须为六位十六进制值")
            if key == "fontFamily" and value not in FONTS:
                raise ValueError("不支持的字体")
            if key == "fontSize" and value not in {
                f"{n}px" for n in (12, 14, 16, 18, 20, 24, 28, 32)
            }:
                raise ValueError("不支持的字号")
            if key == "href" and not valid_link(value):
                raise ValueError("链接地址不安全")
            if key == "target" and value not in {"_blank", "_self"}:
                raise ValueError("不支持的链接目标")
            if key == "rel" and value != "noopener noreferrer nofollow":
                raise ValueError("不支持的链接属性")
            if key == "class":
                raise ValueError("不支持自定义链接样式")
            if key == "title" and len(value) > 500:
                raise ValueError("链接说明过长")
        if self.type == "link" and not attrs.get("href"):
            raise ValueError("链接缺少地址")
        return self


class DocumentNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    attrs: dict[str, Any] | None = None
    text: str | None = None
    marks: list[DocumentMark] | None = Field(default=None, max_length=8)
    content: list["DocumentNode"] | None = None

    @model_validator(mode="after")
    def valid_node(self) -> Self:
        if self.type not in NODE_TYPES:
            raise ValueError("不支持的文档节点")
        children = self.content or []
        if self.type == "text":
            if not self.text or children:
                raise ValueError("无效的文字节点")
        elif self.text is not None or self.marks:
            raise ValueError("文字和样式只能位于文字节点")
        allowed_children = {
            "doc": BLOCKS,
            "paragraph": {"text", "hardBreak"},
            "heading": {"text", "hardBreak"},
            "blockquote": BLOCKS,
            "codeBlock": {"text"},
            "bulletList": {"listItem"},
            "orderedList": {"listItem"},
            "taskList": {"taskItem"},
            "listItem": BLOCKS,
            "taskItem": BLOCKS,
            "table": {"tableRow"},
            "tableRow": {"tableCell", "tableHeader"},
            "tableCell": BLOCKS,
            "tableHeader": BLOCKS,
        }.get(self.type, set())
        if any(child.type not in allowed_children for child in children):
            raise ValueError("无效的文档层级")
        if self.type in {"listItem", "taskItem"} and children and children[0].type != "paragraph":
            raise ValueError("列表项必须以段落开头")
        if (
            self.type
            in {
                "doc",
                "listItem",
                "taskItem",
                "table",
                "tableCell",
                "tableHeader",
                "bulletList",
                "orderedList",
                "taskList",
                "blockquote",
            }
            and not children
        ):
            raise ValueError("文档容器不能为空")
        attrs = self.attrs or {}
        allowed = {
            "heading": {"level", "textAlign", "anchor"},
            "paragraph": {"textAlign"},
            "orderedList": {"start", "type"},
            "taskItem": {"checked"},
            "codeBlock": {"language"},
            "tableCell": {"colspan", "rowspan", "colwidth", "align"},
            "tableHeader": {"colspan", "rowspan", "colwidth", "align"},
        }.get(self.type, set())
        if attrs.keys() - allowed:
            raise ValueError("不支持的段落属性")
        for key, value in attrs.items():
            if value is None:
                if key in {"level", "start", "colspan", "rowspan", "checked"}:
                    raise ValueError("段落和表格尺寸不能为空")
                continue
            if key == "anchor" and (
                not isinstance(value, str) or not re.fullmatch(r"report-section-[\w-]+", value)
            ):
                raise ValueError("无效的章节锚点")
            if key == "level" and (type(value) is not int or value not in range(1, 4)):
                raise ValueError("标题只支持一级至三级")
            if key in {"textAlign", "align"} and (
                not isinstance(value, str)
                or value
                not in {
                    "left",
                    "center",
                    "right",
                    "justify",
                }
            ):
                raise ValueError("不支持的对齐方式")
            if key in {"start", "colspan", "rowspan"} and (
                type(value) is not int or not 1 <= value <= (1000 if key == "start" else 20)
            ):
                raise ValueError("无效的列表或表格尺寸")
            if key == "colwidth" and (
                not isinstance(value, list)
                or len(value) > 50
                or any(type(n) is not int or not 0 <= n <= 2000 for n in value)
            ):
                raise ValueError("无效的列宽")
            if key == "checked" and type(value) is not bool:
                raise ValueError("无效的任务状态")
            if key == "type" and (
                not isinstance(value, str) or value not in {"1", "a", "A", "i", "I"}
            ):
                raise ValueError("不支持的列表样式")
            if key == "language" and (
                not isinstance(value, str) or not re.fullmatch(r"[\w+-]{1,30}", value)
            ):
                raise ValueError("无效的代码语言")
        if self.type == "table":
            validate_table(children)
        return self


class ReportDocument(DocumentNode):
    type: Literal["doc"] = "doc"

    @model_validator(mode="before")
    @classmethod
    def bounded_tree(cls, value: Any) -> Any:
        if isinstance(value, dict):
            stack = [(value, 0)]
            count = chars = 0
            while stack:
                node, depth = stack.pop()
                count += 1
                if not isinstance(node, dict) or depth > 16 or count > 10000:
                    raise ValueError("文档层级或节点数量超出限制")
                chars += len(node.get("text", "")) if isinstance(node.get("text"), str) else 0
                children = node.get("content")
                if children is not None and not isinstance(children, list):
                    raise ValueError("文档子节点必须为列表")
                stack.extend((child, depth + 1) for child in children or [])
            if chars > 200000 or len(json.dumps(value, ensure_ascii=False)) > 1000000:
                raise ValueError("文档超过大小限制")
        return value


class ReportDocumentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    document: ReportDocument
