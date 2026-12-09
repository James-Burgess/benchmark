"""Tests for escaping, element building, number formats and page structure."""

import unittest

import markup
from htmlcheck import unclosed
from markup import esc, join, num, page, percent, raw, score, tag, thousands


class EscapeTests(unittest.TestCase):
    def test_text_is_escaped_for_elements_and_attributes(self):
        self.assertEqual(str(esc("<b>&'\"")), "&lt;b&gt;&amp;&#x27;&quot;")

    def test_plain_children_are_escaped(self):
        self.assertEqual(str(tag("p", "a < b & c")), "<p>a &lt; b &amp; c</p>")

    def test_safe_children_pass_through(self):
        built = tag("b", raw("<i>x</i>"))
        self.assertEqual(str(built), "<b><i>x</i></b>")

    def test_a_safe_value_is_still_a_string(self):
        self.assertIsInstance(tag("b", "x"), str)

    def test_join_escapes_plain_parts_and_keeps_safe_ones(self):
        self.assertEqual(str(join(["a <", raw("<b>")], sep="\n")), "a &lt;\n<b>")


class TagTests(unittest.TestCase):
    def test_attributes_keep_their_order_and_are_escaped(self):
        built = tag("a", "run", href="runs/x.html", class_="run")
        self.assertEqual(str(built), '<a href="runs/x.html" class="run">run</a>')

    def test_attribute_values_are_escaped(self):
        self.assertEqual(
            str(tag("span", "x", title='say "hi"')),
            '<span title="say &quot;hi&quot;">x</span>',
        )

    def test_underscores_become_hyphens_and_a_trailing_one_drops(self):
        built = tag("span", "x", aria_hidden="true", data_fill="0.5", for_="a")
        self.assertEqual(
            str(built), '<span aria-hidden="true" data-fill="0.5" for="a">x</span>'
        )

    def test_false_and_none_attributes_are_left_out_but_zero_stays(self):
        built = tag("td", "1", hidden=False, colspan=None, tabindex=0)
        self.assertEqual(str(built), '<td tabindex="0">1</td>')

    def test_a_true_attribute_has_no_value(self):
        self.assertEqual(str(tag("input", disabled=True)), "<input disabled>")

    def test_a_class_list_is_joined_with_spaces(self):
        self.assertEqual(
            str(tag("tr", class_=("run", "lead"))), '<tr class="run lead"></tr>'
        )

    def test_void_elements_do_not_close(self):
        self.assertEqual(str(tag("br")), "<br>")
        self.assertEqual(
            str(tag("img", src="a.png", alt="")), '<img src="a.png" alt="">'
        )

    def test_empty_svg_elements_close_themselves(self):
        self.assertEqual(str(tag("path", d="M0 0")), '<path d="M0 0" />')

    def test_empty_html_elements_still_have_an_end_tag(self):
        self.assertEqual(str(tag("td")), "<td></td>")

    def test_children_are_nested_in_order(self):
        built = tag("ul", tag("li", "one"), tag("li", "two"))
        self.assertEqual(str(built), "<ul><li>one</li><li>two</li></ul>")


class NumberTests(unittest.TestCase):
    def test_num_keeps_at_most_two_decimals(self):
        self.assertEqual(
            [num(22.53), num(10.0), num(8.8235), num(7.647)],
            ["22.53", "10", "8.82", "7.65"],
        )

    def test_num_marks_a_missing_value(self):
        self.assertEqual(num(None), "not recorded")
        self.assertEqual(num(None, "n/a"), "n/a")

    def test_score_has_one_decimal(self):
        self.assertEqual(score(87.0), "87.0")

    def test_thousands_separates_groups(self):
        self.assertEqual(thousands(5_240_950), "5,240,950")
        self.assertEqual(thousands(None), "not recorded")

    def test_percent_has_one_decimal(self):
        self.assertEqual(percent(84.6), "84.6%")
        self.assertEqual(percent(None), "not recorded")


class PageTests(unittest.TestCase):
    def test_page_is_a_complete_document_with_a_relative_stylesheet(self):
        html_text = page("Scores <b>", raw("<p>Body</p>"), "style.css")
        self.assertTrue(html_text.startswith("<!doctype html>"))
        self.assertIn('<html lang="en">', html_text)
        self.assertIn("<title>Scores &lt;b&gt;</title>", html_text)
        self.assertIn('<link rel="stylesheet" href="style.css">', html_text)
        self.assertIn("<body><p>Body</p></body>", html_text)
        self.assertEqual(unclosed(html_text), [])

    def test_page_links_the_stylesheet_relative_to_the_page(self):
        html_text = page("Run", raw("<p>x</p>"), "../style.css")
        self.assertIn('href="../style.css"', html_text)

    def test_page_names_the_commit_it_was_built_from(self):
        html_text = page(
            "Scores", raw("<p>x</p>"), "style.css", footer="master@a1b2c3d"
        )
        self.assertIn("<footer>Built from master@a1b2c3d</footer>", html_text)

    def test_page_has_no_footer_without_a_commit_label(self):
        html_text = page("Scores", raw("<p>x</p>"), "style.css")
        self.assertNotIn("<footer>", html_text)

    def test_page_footer_text_is_escaped(self):
        html_text = page("Scores", raw("<p>x</p>"), "style.css", footer="<b>")
        self.assertIn("<footer>Built from &lt;b&gt;</footer>", html_text)
