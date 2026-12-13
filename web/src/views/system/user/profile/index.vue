<template>
   <div class="app-container">
      <el-row :gutter="20">
         <el-col :span="6" :xs="24">
            <el-card class="box-card">
               <template v-slot:header>
                 <div class="clearfix">
                   <span>{{ $t('sysAdmin.profile.personalInfo') }}</span>
                 </div>
               </template>
               <div>
                  <div class="text-center">
                     <userAvatar />
                  </div>
                  <ul class="list-group list-group-striped">
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-user" />{{ $t('sysAdmin.user.userName') }}
                        <div class="pull-right">{{ state.user.userName }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-user" />{{ $t('sysAdmin.user.userId') }}
                        <div class="pull-right">{{ state.user.userId }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-iphone" />{{ $t('sysAdmin.user.phone') }}
                        <div class="pull-right">{{ state.user.phonenumber }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-message" />{{ $t('sysAdmin.user.userEmail') }}
                        <div class="pull-right">{{ state.user.email }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-office-building" />{{ $t('sysAdmin.user.deptName') }}
                        <div class="pull-right" v-if="state.user.dept">{{ state.user.dept.deptName }} / {{ state.postGroup }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-avatar" />{{ $t('sysAdmin.user.ownRoles') }}
                        <div class="pull-right">{{ state.roleGroup }}</div>
                     </li>
                     <li class="list-group-item">
                        <svg-icon icon-class="el-icon-calendar" />{{ $t('sysAdmin.user.createDate') }}
                        <div class="pull-right">{{ state.user.createTime }}</div>
                     </li>
                  </ul>
               </div>
            </el-card>
         </el-col>
         <el-col :span="18" :xs="24">
            <el-card>
               <template v-slot:header>
                 <div class="clearfix">
                   <span>{{ $t('sysAdmin.profile.basicProfile') }}</span>
                 </div>
               </template>
               <el-tabs v-model="activeTab">
                  <el-tab-pane :label="$t('sysAdmin.profile.basicProfile')" name="userinfo">
                     <userInfo :user="state.user" />
                  </el-tab-pane>
                  <el-tab-pane :label="$t('sysAdmin.profile.resetPwdTab')" name="resetPwd">
                     <resetPwd />
                  </el-tab-pane>
                  <el-tab-pane :label="$t('sysAdmin.profile.securityTab')" name="security">
                     <security />
                  </el-tab-pane>
                  <el-tab-pane :label="$t('sysAdmin.profile.oauthTab')" name="oauth">
                     <oauthBinding />
                  </el-tab-pane>
               </el-tabs>
            </el-card>
         </el-col>
      </el-row>
   </div>
</template>

<script setup name="Profile">
import userAvatar from "./userAvatar";
import userInfo from "./userInfo";
import resetPwd from "./resetPwd";
import security from "./security";
import oauthBinding from "./oauthBinding";
import { getUserProfile } from "@/api/system/user";

const activeTab = ref("userinfo");
const state = reactive({
  user: {},
  roleGroup: {},
  postGroup: {}
});

function getUser() {
  getUserProfile().then(response => {
    state.user = response.data;
    state.roleGroup = response.roleGroup;
    state.postGroup = response.postGroup;
  });
};

getUser();
</script>
