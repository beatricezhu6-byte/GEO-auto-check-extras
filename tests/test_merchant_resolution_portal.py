from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class MerchantResolutionPortalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.portal = (ROOT / "portal.html").read_text(encoding="utf-8")

    def test_browser_sets_a_deadline_for_public_profile_lookup(self):
        self.assertIn("AbortSignal.timeout(15000)", self.portal)

    def test_timeout_message_does_not_leave_user_stuck(self):
        self.assertIn("核验等待时间较长", self.portal)
        self.assertIn("您可以补充详细地址或平台链接", self.portal)


    def test_ambiguous_candidates_can_be_selected_safely(self):
        self.assertIn('id="merchant-candidates"', self.portal)
        self.assertIn("renderMerchantCandidates", self.portal)
        self.assertIn("document.createElement('button')", self.portal)
        self.assertIn("card.textContent", self.portal)
        self.assertIn("candidate.storefront_name", self.portal)
        self.assertIn("candidate.platform_url", self.portal)
        self.assertIn("候选门店", self.portal)
        self.assertIn("地址：", self.portal)
        self.assertIn("电话：", self.portal)
        self.assertIn("来源：", self.portal)
        self.assertIn("选择这家", self.portal)
        self.assertIn("trustedMerchantSource", self.portal)
        self.assertIn("amap.com", self.portal)
        self.assertIn("高德地图", self.portal)
        self.assertIn("if(sourceLabel)", self.portal)
        self.assertNotIn("sourceLabel='公开网页'", self.portal)

    def test_valid_unrecognized_source_shows_its_domain_without_claiming_a_platform(self):
        self.assertIn("公开网页（${host.replace(/^www\\./,'')}）", self.portal)
        self.assertIn("catch(_){return ''}", self.portal)
        self.assertIn("source.textContent=`来源：${sourceLabel}`", self.portal)

    def test_candidate_cards_hide_missing_optional_rows(self):
        self.assertIn("if(candidateAddress)card.appendChild(address)", self.portal)
        self.assertIn("if(candidate.store_phone)card.appendChild(phone)", self.portal)
        self.assertNotIn("candidate.address||'未注明'", self.portal)
        self.assertNotIn("candidate.store_phone||'未注明'", self.portal)

    def test_candidate_cards_apply_generic_display_cleanup(self):
        self.assertIn("cleanCandidateName", self.portal)
        self.assertIn("cleanCandidateAddress", self.portal)
        self.assertIn("name.textContent=cleanCandidateName(candidate.storefront_name)", self.portal)
        self.assertIn("address.textContent=`地址：${cleanCandidateAddress(candidate.address)}`", self.portal)

    def test_changing_merchant_identity_invalidates_previous_resolved_profile(self):
        self.assertIn("merchant_resolution_fingerprint", self.portal)
        self.assertIn("invalidateResolvedMerchantProfile", self.portal)
        self.assertIn("identityFields.forEach", self.portal)
        self.assertIn("clearResolvedMerchantFields", self.portal)
        self.assertIn("candidateBox.replaceChildren()", self.portal)


if __name__ == "__main__":
    unittest.main()
