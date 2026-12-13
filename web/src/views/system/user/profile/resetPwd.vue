<template>
   <el-form ref="pwdRef" :model="user" :rules="rules" label-width="80px">
      <el-form-item :label="$t('sysAdmin.profile.oldPassword')" prop="oldPassword">
         <el-input v-model="user.oldPassword" :placeholder="$t('sysAdmin.profile.oldPasswordPlaceholder')" type="password" show-password />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.profile.newPassword')" prop="newPassword">
         <el-input v-model="user.newPassword" :placeholder="$t('sysAdmin.profile.newPasswordPlaceholder')" type="password" show-password />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.profile.confirmPassword')" prop="confirmPassword">
         <el-input v-model="user.confirmPassword" :placeholder="$t('sysAdmin.profile.confirmPasswordPlaceholder')" type="password" show-password/>
      </el-form-item>
      <el-form-item>
      <el-button type="primary" @click="submit">{{ $t('sysAdmin.common.save') }}</el-button>
      <el-button type="danger" @click="close">{{ $t('sysAdmin.common.close') }}</el-button>
      </el-form-item>
   </el-form>
</template>

<script setup>
import { updateUserPwd } from "@/api/system/user";
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const { proxy } = getCurrentInstance();

const user = reactive({
  oldPassword: undefined,
  newPassword: undefined,
  confirmPassword: undefined
});

const equalToPassword = (rule, value, callback) => {
  if (user.newPassword !== value) {
    callback(new Error(t('sysAdmin.profile.pwdMismatch')));
  } else {
    callback();
  }
};
const rules = ref({
  oldPassword: [{ required: true, message: t('sysAdmin.profile.oldPasswordRequired'), trigger: "blur" }],
  newPassword: [{ required: true, message: t('sysAdmin.profile.newPasswordRequired'), trigger: "blur" }, { min: 6, max: 20, message: t('sysAdmin.profile.pwdLengthLimit'), trigger: "blur" }],
  confirmPassword: [{ required: true, message: t('sysAdmin.profile.confirmPasswordRequired'), trigger: "blur" }, { required: true, validator: equalToPassword, trigger: "blur" }]
});

/** 提交按钮 */
function submit() {
  proxy.$refs.pwdRef.validate(valid => {
    if (valid) {
      updateUserPwd(user.oldPassword, user.newPassword).then(response => {
        proxy.$modal.msgSuccess(t('sysAdmin.common.modifySuccess'));
      });
    }
  });
};
/** 关闭按钮 */
function close() {
  proxy.$tab.closePage();
};
</script>
