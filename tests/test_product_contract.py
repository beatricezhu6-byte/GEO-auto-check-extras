import ast
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def assigned_literal(path, variable):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == variable for target in node.targets):
                return ast.literal_eval(node.value)
    raise AssertionError(f"{variable} is not a literal assignment in {path.name}")


class ProductContractTests(unittest.TestCase):
    def test_admin_service_catalog_matches_backend_products(self):
        products = assigned_literal(ROOT / "app.py", "PRODUCTS")
        direct = assigned_literal(ROOT / "app.py", "DIRECT_PURCHASE_PRODUCTS")
        admin = (ROOT / "admin.html").read_text(encoding="utf-8")
        expected_services = {
            "geo_quarter": ("GEO 可见性服务 · 季度", 1299.0, "¥1,299"),
            "geo_half_year": ("GEO 可见性服务 · 半年", 1999.0, "¥1,999"),
            "geo_year": ("GEO 可见性服务 · 全年", 2999.0, "¥2,999"),
            "matrix_basic": ("矩阵系统 · 基础版", 850.0, "¥850"),
            "matrix_operation": ("矩阵系统 · 运营版", 2690.0, "¥2,690"),
            "matrix_multi_20": ("矩阵系统 · 多账号版", 3370.0, "¥3,370"),
        }

        self.assertEqual({"detect"}, direct)
        self.assertEqual(set(expected_services), set(products) - direct)
        for code, (name, amount, display_price) in expected_services.items():
            self.assertEqual(name, products[code]["name"])
            self.assertEqual(amount, products[code]["amount"])
            self.assertEqual(0, products[code]["credits"])
            self.assertIn(f"['{code}','{name}','{display_price}']", admin)


if __name__ == "__main__":
    unittest.main()
