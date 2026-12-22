# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

##
# Sign into msa
# 
# Setup instructions:
##

import base64
import hashlib
import hmac
import os
import logging
import time
import core.app_scenario
from core.parameters import Params
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys


class msaPrep(core.app_scenario.Scenario):
    """Scenario to prepare a Microsoft account (MSA) on a Windows device."""
    module = __module__.split('.')[-1]

    # Set default parameters
    Params.setDefault(module, 'local_admin_password', '')

    is_prep = True
    hide_ui = False

    def runTest(self):
        # Get parameters
        self.msa_otp_secret = Params.get('global', 'msa_otp_secret')
        if self.msa_otp_secret != None:
            self.msa_otp_secret = self.msa_otp_secret.replace(" ", "")
        self.msa_account = Params.get('global', 'msa_account')
        self.dut_password = Params.get('global', 'dut_password')
        self.local_admin_password = Params.get(self.module, 'local_admin_password')
        self.local_execution = (Params.get('global', 'local_execution'))

        # If MSA account is not specified, skip this prep
        if self.msa_account == "" or self.dut_password == "":
            logging.info("MSA account or password not specified, skipping msa_prep.")
            self._status_window("MSA account or password not specified, skipping account setup.")
            self.createPrepStatusControlFile()
            return

        self._status_window(f"Setting up MSA account:\n[color=white]{self.msa_account}[/color]")
        
        # Delete entries created for Local Account
        self._call(["cmd.exe", '/C reg delete "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v DefaultUserName /f > null 2>&1'], expected_exit_code="")
        self._call(["cmd.exe", '/C reg delete "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v AutoAdminlogon /f > null 2>&1'], expected_exit_code="")

        logging.info("Launching WinAppDriver.exe on DUT.")
        self._call([(self.dut_exec_path + "\\WindowsApplicationDriver\\WinAppDriver.exe"), (self.dut_resolved_ip + " " + self.app_port)], blocking=False)
        desired_caps = {}
        desired_caps["app"] = "Root"
        self.driver = self._launchApp(desired_caps)
        time.sleep(1)
        self._call(["cmd.exe", '/C start ms-settings:'])
        time.sleep(3)
        # Maximize to make sure that "Accounts" will be visible
        try:
            self.driver.find_element_by_name("Maximize Settings").click()
            time.sleep(2)
        except:
            pass
        self.driver.find_element_by_name("Accounts").click()
        time.sleep(3)
        try:
            self.driver.find_element_by_name("Your info").click()
            time.sleep(2)
            self.driver.find_element_by_name("Sign in with a Microsoft account instead").click()
        except:
            # Set auto login MSA Account
            self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v DefaultUserName /t REG_SZ /d ' + self.msa_account + ' /f > null 2>&1'])
            self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v DefaultPassword /t REG_SZ /d ' + self.dut_password + ' /f > null 2>&1'])
            self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v AutoAdminlogon /t REG_SZ /d 1 /f > null 2>&1'])

            # Turn off Surface notifications
            self._call(["cmd.exe", '/C reg add "HKCU\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Notifications\\Settings\\Microsoft.SurfaceHub_8wekyb3d8bbwe!App" /v Enabled /t REG_DWORD /d 0 /f > null 2>&1'])
            self.createPrepStatusControlFile()
            return
        time.sleep(3)
        email = WebDriverWait(self.driver, 30).until(EC.presence_of_element_located((By.NAME, 'Enter your email, phone, or Skype.')))
        email.click()
        email.send_keys(self.msa_account)
        time.sleep(3)
        self.driver.find_element_by_name("Next").click()
        time.sleep(3)

        # Handle pop-ups: "Use your password instead" and "Use my password"
        try:
            for popup_name in ["Use your password instead", "Use my password"]:
                popups = self.driver.find_elements_by_name(popup_name)
                if popups:
                    popups[0].click()
                    time.sleep(2)
        except Exception as e:
            logging.info(f"No password pop-up found: {e}")

        password = self.driver.find_element_by_xpath('//*[contains(@Name,"' + "Enter the password" + '")]')
        password.click()
        password.send_keys(self.dut_password)
        time.sleep(3)
        self.driver.find_element_by_name("Sign in").click()
        time.sleep(5)

        # Handle OTP prompt if it appears
        try:
            otp_input = WebDriverWait(self.driver, 10).until(EC.presence_of_element_located((By.XPATH, '//Edit[@Name="Enter code"]')))
            self._page_source(self.driver)
        except TimeoutException:
            logging.info("OTP prompt not found.")
        else:
            otp_input.click()
            otp_code = self.get_totp(self.msa_otp_secret)
            otp_input.send_keys(otp_code + Keys.RETURN)
            # self._send_text(otp_code)
            # self.driver.find_element_by_name("Next").click()
            time.sleep(3)

        self.driver.find_element_by_name("Next").click()
        time.sleep(20)
        # if self.local_admin_password != "":
        try:
            localpassword = self.driver.find_element_by_xpath('//*[contains(@Name,"' + "Current Windows password" + '")]')
            localpassword.click()
            localpassword.send_keys(self.local_admin_password)
            self.driver.find_element_by_name("Next").click()
            time.sleep(2)
        except:
            pass

        try:
            skip = WebDriverWait(self.driver, 10).until(EC.presence_of_element_located((By.NAME, 'Skip for now')))
            skip.click()
        except:
            logging.info("Skip for now not found.")
            pass
        time.sleep(1)

        # Verify account was set properly
        found_account = ""
        try:
            found_accounts = self._call(["powershell.exe", r"(get-childitem hkcu:\Software\Microsoft\IdentityCRL\UserExtendedProperties\ | select pschildname).pschildname"], expected_exit_code="", fail_on_exception=False)
            found_account = found_accounts.split("\n")[0] if found_accounts else ""
            found_account = found_account.strip().lower()
        except:
            pass
        msa_account = self.msa_account.strip().lower()
        if msa_account != found_account:
            logging.error(f"MSA account verification failed. Expected: {msa_account}, Found: {found_account}")
            # self.fail("MSA account verification failed.")

        # Set auto login MSA Account
        self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v DefaultUserName /t REG_SZ /d ' + self.msa_account + ' /f > null 2>&1'])
        self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v DefaultPassword /t REG_SZ /d ' + self.dut_password + ' /f > null 2>&1'])
        self._call(["cmd.exe", '/C reg add "HKLM\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon" /v AutoAdminlogon /t REG_SZ /d 1 /f > null 2>&1'])

        # Turn off Surface notifications
        self._call(["cmd.exe", '/C reg add "HKCU\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Notifications\\Settings\\Microsoft.SurfaceHub_8wekyb3d8bbwe!App" /v Enabled /t REG_DWORD /d 0 /f > null 2>&1'])

        # Set user password to never expire
        if Params.get("global", "local_execution") == "0":
            userprofile = self._call(["powershell.exe", "$env:UserName"])
        else:
            userprofile = os.getlogin()
        self._call(["powershell.exe", 'Set-LocalUser -Name ' + userprofile + ' -PasswordNeverExpires 1'])
        
        self.createPrepStatusControlFile()

    def tearDown(self):
        core.app_scenario.Scenario.tearDown(self)
        self._kill("SystemSettings")
        self._kill("WinAppDriver")


    def kill(self):
        try:
            logging.debug("Killing SystemSettings.exe")
            self._kill("SystemSettings.exe")
        except:
            pass
        
        try:
            logging.debug("Killing WinAppDriver.exe")
            self._kill("WinAppDriver.exe")
        except:
            pass

    @staticmethod
    def get_totp(secret: str) -> str:
        # Generate a six-digit TOTP using SHA-1 and a 30-second interval.
        normalized = ''.join(char for char in secret.upper() if char in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567')
        if not normalized:
            raise ValueError("MSA OTP secret must contain a Base32 key.")
        key = base64.b32decode(normalized + '=' * (-len(normalized) % 8))
        counter = int(time.time() // 30).to_bytes(8, byteorder='big')
        digest = hmac.new(key, counter, hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        binary = int.from_bytes(digest[offset:offset + 4], byteorder='big') & 0x7FFFFFFF
        return f"{binary % 1000000:06d}"
