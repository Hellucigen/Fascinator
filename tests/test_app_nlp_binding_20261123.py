# -*- coding: utf-8 -*-
"""回归锁：app.py 的 fas_log 局部绑定 UnboundLocalError（2026-11-23）。

process_nlp 的 reply_gate 段曾残留 `import fas_log`，Python 静态地把它视为
整函数局部名，导致函数开头的 `fas_log.new_trace("nlp")` 抛
UnboundLocalError —— 所有 POST /api/nlp 对话 500，请求→动机翻译
（harvest_activity_request，4769 行）根本走不到。同项目 6105/6778 已修同类，
此处补齐并用 AST 静态锁定，避免再漏。
"""
import ast
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_APP = os.path.normpath(os.path.join(_HERE, "..", "app.py"))


def local_fas_log_bindings():
    """返回 [(函数名, 函数行号, 绑定行号)]：函数内对 fas_log 的局部绑定。"""
    tree = ast.parse(open(_APP, encoding="utf-8").read())
    out = []

    class V(ast.NodeVisitor):
        def _check(self, node):
            binds = []
            for n in ast.walk(node):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        if a.name == "fas_log":
                            binds.append(n.lineno)
                elif isinstance(n, ast.ImportFrom) and n.module == "fas_log":
                    binds.append(n.lineno)
                elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    targets = (n.targets if isinstance(n, ast.Assign)
                               else [n.target])
                    for t in targets:
                        if isinstance(t, ast.Name) and t.id == "fas_log":
                            binds.append(n.lineno)
            if binds:
                out.append((node.name, node.lineno, binds))

        def visit_FunctionDef(self, node):
            self._check(node)
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node):
            self._check(node)
            self.generic_visit(node)

    V().visit(tree)
    return out


def test_no_local_fas_log_binding():
    bad = local_fas_log_bindings()
    assert not bad, "函数内局部绑定 fas_log 触发 UnboundLocalError: %s" % bad


def test_process_nlp_uses_module_level_fas_log():
    src = open(_APP, encoding="utf-8").read()
    assert "def process_nlp():" in src
    assert 'fas_log.new_trace("nlp")' in src


if __name__ == "__main__":
    test_no_local_fas_log_binding()
    test_process_nlp_uses_module_level_fas_log()
    print("通过 2 条：fas_log 无函数内局部绑定；process_nlp 用模块级导入")
