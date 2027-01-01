import unittest

from backends import problems


class ProblemTests(unittest.TestCase):
    def test_says_what_to_do_and_keeps_the_code(self):
        for code, said in (('HTTP_401', 'activation code and PIN (HTTP_401)'), ('HTTP_503', "Fetch's service has a problem"),
                           ('WRONG_LOGIN', 'Phoenix box did not accept'), (None, '(LOGIN_FAILED)'),
                           ('NETWORK_ERROR', 'internet connection')):
            self.assertIn(said, problems.explain(code))
        self.assertNotIn('activation code', problems.explain('DISCONNECTED'), 'the login had worked')
        for code in (problems.NO_BOX, problems.NO_LOGIN):
            self.assertNotIn(code, problems.explain(code))


if __name__ == '__main__':
    unittest.main()
